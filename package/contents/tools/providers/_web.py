# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared by the providers read through a signed-in web session.

These services answer a browser session rather than an API key. CodexBar
accepts the session in three shapes, and so does every provider here: a
Cookie header, a cURL command copied from the browser's network panel (its
-H flags are parsed), or the bare session-token value. Their endpoints also
answer like a web page rather than an API: a signed-out session is a
401/403 or a login page. These helpers keep that handling in one place.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from ._sdk import (
    Context,
    Response,
    epoch_seconds,
    error,
    forbidden,
    has_session,
    rate_limited,
    strip_cookie_prefix,
    unauthenticated,
)

# CodexBar's CurlCaptureParser: -H / --header followed by an ANSI-C, single-,
# double-quoted, or bare argument.
_CURL_HEADER = re.compile(
    r"""(?s)(?:^|\s)(?:-H|--header)(?:\s+|=|(?=['"$]))"""
    r"""(?:\$'((?:\\.|[^'])*)'|'([^']*)'|"((?:\\.|[^"])*)"|(\S+))"""
)
_CURL_URL = re.compile(r"""(?:^|\s)(?:\$?'|")?(https?://[^\s'"]+)""")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_HEADER_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")


def _safe_header_value(value: str) -> bool:
    return bool(value) and not _CONTROL_CHARS.search(value)


def is_curl(raw: str) -> bool:
    return raw.lstrip().lower().startswith("curl ")


def is_bare(raw: str) -> bool:
    """A bare token: no cookie pairs, no header syntax."""
    text = raw.strip()
    return bool(text) and "=" not in text and ";" not in text and not is_curl(text)


def curl_headers(raw: str) -> dict[str, str]:
    """The -H headers of a cURL capture, keyed by lower-case name."""
    headers: dict[str, str] = {}
    for match in _CURL_HEADER.finditer(raw):
        field = next((group for group in match.groups() if group is not None), "")
        name, sep, value = field.partition(":")
        clean_name = name.strip().lower()
        clean_value = value.strip()
        if sep and _HEADER_NAME.fullmatch(clean_name) and _safe_header_value(clean_value):
            headers.setdefault(clean_name, clean_value)
    # `-b 'a=b'` / `--cookie 'a=b'` is how some browsers export cookies.
    if "cookie" not in headers:
        found = re.search(r"""(?:^|\s)(?:-b|--cookie)\s+(?:'([^']*)'|"([^"]*)"|(\S+))""", raw)
        if found:
            value = next(group for group in found.groups() if group is not None).strip()
            if _safe_header_value(value):
                headers["cookie"] = value
    return headers


def curl_url(raw: str) -> str | None:
    stripped = _CURL_HEADER.sub(" ", raw)
    match = _CURL_URL.search(stripped)
    return match.group(1) if match else None


def pasted(ctx: Context, env: Sequence[str] = ()) -> str | None:
    """The raw pasted credential (providers.json "cookie", then env vars)."""
    if ctx.cookie_source() == "off":
        return None
    value = ctx.setting("cookie", env)
    return value if isinstance(value, str) and value.strip() else None


def cookie_header(
    ctx: Context, domains: Sequence[str], required: Sequence[str] = (), *, env: Sequence[str] = ()
) -> str | None:
    """ctx.cookie(), but also taking the Cookie header out of a pasted cURL capture."""
    raw = pasted(ctx, env)
    if raw and is_curl(raw):
        header = curl_headers(raw).get("cookie")
        cleaned = strip_cookie_prefix(header) if header else ""
        if _safe_header_value(cleaned) and has_session(cleaned, required):
            return cleaned
        return None
    header = ctx.cookie(domains, required, env=env)
    return header if header and _safe_header_value(header) else None


def credentials(
    ctx: Context,
    domains: Sequence[str],
    required: Sequence[str] = (),
    *,
    env: Sequence[str] = (),
    token_key: str = "sessionToken",
    token_env: Sequence[str] = (),
) -> list[str]:
    """Every credential to try, in order, each a Cookie header or a bare token.

    A pasted header (or cURL capture) or a browser cookie comes first; a bare
    token pasted as the cookie, or set as `token_key` / `token_env`, after it.
    cookieSource "off" disables all of them, as it does in CodexBar.
    """
    if ctx.cookie_source() == "off":
        return []
    found: list[str] = []
    raw = pasted(ctx, env)
    if raw and is_bare(raw):
        cleaned = raw.strip()
        if _safe_header_value(cleaned):
            found.append(cleaned)
    else:
        header = cookie_header(ctx, domains, required, env=env)
        if header:
            found.append(header)
    token = ctx.secret(token_key, env=token_env)
    if token:
        cleaned_token = token.strip()
        if _safe_header_value(cleaned_token):
            found.append(cleaned_token)
    unique: list[str] = []
    for item in found:
        if item and item not in unique:
            unique.append(item)
    return unique


def epoch(value: Any) -> Any:
    """A reset time as a web console sends it: epoch seconds or milliseconds
    (see epoch_seconds), or an ISO string passed through for iso()."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return epoch_seconds(value)
    return value


# --- web responses ---------------------------------------------------------------


def session_expired(name: str) -> dict[str, Any]:
    return unauthenticated(f"{name} session expired; sign in again or paste a fresh Cookie header")


def web_failure(response: Response, name: str, *, expired: Sequence[int] = (401, 403)) -> dict[str, Any]:
    """The record for a website response that did not succeed."""
    if response.error:
        return error(f"{name} request failed: {response.error}")
    if response.status in expired:
        return session_expired(name)
    if response.status == 403:
        return forbidden(f"{name} denied access to usage for this account")
    if response.status == 429:
        return rate_limited()
    if response.status == 408 or response.status >= 500:
        return error(f"{name} is unavailable (HTTP {response.status})")
    return error(f"{name} request failed (HTTP {response.status})")


def is_html(response: Response) -> bool:
    content_type = (response.header("Content-Type") or "").lower()
    return "text/html" in content_type or response.text.lstrip().startswith("<")
