# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared pieces for the browser-session providers (replicate, raycast, …).

Their website endpoints answer like a browser page, not like an API: a
signed-out session is a 401/403 or a login page, and some only answer
requests that look same-origin. These helpers keep that handling in one place.
"""

from __future__ import annotations

from typing import Any, Sequence

from ._sdk import Response, error, rate_limited, unauthenticated

# Some console backends (Cloudflare in front) refuse urllib's own User-Agent.
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)


def session_expired(name: str) -> dict[str, Any]:
    return unauthenticated(f"{name} session expired; sign in again or paste a fresh Cookie header")


def web_failure(response: Response, name: str, *, expired: Sequence[int] = (401, 403)) -> dict[str, Any]:
    """The record for a website response that did not succeed."""
    if response.error:
        return error(f"{name} request failed: {response.error}")
    if response.status in expired:
        return session_expired(name)
    if response.status == 403:
        return {"state": "forbidden", "detail": f"{name} denied access to usage for this account"}
    if response.status == 429:
        return rate_limited()
    if response.status == 408 or response.status >= 500:
        return error(f"{name} is unavailable (HTTP {response.status})")
    return error(f"{name} request failed (HTTP {response.status})")


def is_html(response: Response) -> bool:
    content_type = (response.header("Content-Type") or "").lower()
    return "text/html" in content_type or response.text.lstrip().startswith("<")


def usd(amount: float) -> str:
    return f"-${-amount:,.2f}" if amount < 0 else f"${amount:,.2f}"
