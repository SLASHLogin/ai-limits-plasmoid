# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Small helpers shared by the API-key balance and quota providers.

The leading underscore keeps the provider loader from treating this file as a
provider of its own.
"""

from __future__ import annotations

from typing import Any, Sequence
from urllib.parse import urlsplit

from ._sdk import Context, num


def https_endpoint(ctx: Context, env: Sequence[str], default: str, key: str = "baseUrl") -> str | None:
    """An endpoint override under CodexBar's policy: HTTPS, or a bare host
    (which means HTTPS). The default when nothing is set; None when the
    override is not acceptable, so the caller can say so instead of quietly
    sending the key somewhere else."""
    raw = ctx.setting(key, env)
    if not isinstance(raw, str) or not raw:
        return default
    text = raw.strip()
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname
        # Reading the port validates it: "http:gw.local" becomes host "http"
        # with port "gw.local", which only fails here.
        parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not host or parts.username or parts.password:
        return None
    if any(character.isspace() for character in text) or "%" in parts.netloc:
        return None
    # "HTTPS://Host" is valid; hand callers the canonical lowercase scheme so
    # none of them has to match it case-insensitively.
    return "https" + text[len(parts.scheme):]


def split_query(url: str) -> tuple[str, str]:
    """The URL up to its query or fragment, without trailing slashes, and the rest."""
    cut = min((index for index in (url.find("?"), url.find("#")) if index >= 0), default=len(url))
    return url[:cut].rstrip("/"), url[cut:]


def money(amount: float, currency: str = "USD") -> str:
    symbol = {"USD": "$", "CNY": "¥", "EUR": "€"}.get(currency.upper())
    if symbol:
        sign = "-" if amount < 0 else ""
        return f"{sign}{symbol}{abs(amount):,.2f}"
    return f"{amount:,.2f} {currency.upper()}"


def amount(value: Any) -> float | int | None:
    """A finite number, negatives allowed (balances can be overdrawn)."""
    return num(value, allow_negative=True)


def title_case(text: str) -> str:
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.replace("_", " ").split())
