# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared helpers for the browser-session providers (Perplexity, Manus, …).

These services answer a signed-in web session rather than an API key, and
CodexBar accepts the session in three shapes, which every provider here
accepts too: a Cookie header, a cURL command copied from the browser's
network panel (its -H flags are parsed), or the bare session-token value.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from ._sdk import Context, cookie_pairs, strip_cookie_prefix

# CodexBar's CurlCaptureParser: -H / --header followed by an ANSI-C, single-,
# double-quoted, or bare argument.
_CURL_HEADER = re.compile(
    r"""(?s)(?:^|\s)(?:-H|--header)(?:\s+|=|(?=['"$]))"""
    r"""(?:\$'((?:\\.|[^'])*)'|'([^']*)'|"((?:\\.|[^"])*)"|(\S+))"""
)
_CURL_URL = re.compile(r"""(?:^|\s)(?:\$?'|")?(https?://[^\s'"]+)""")

BROWSER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)


def cookie_source(ctx: Context) -> str:
    """auto | manual | off, as the provider's cookieSource setting says."""
    return str(ctx.config.get("cookieSource", "auto")).strip().lower() or "auto"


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
        if sep and name.strip() and value.strip():
            headers.setdefault(name.strip().lower(), value.strip())
    # `-b 'a=b'` / `--cookie 'a=b'` is how some browsers export cookies.
    if "cookie" not in headers:
        found = re.search(r"""(?:^|\s)(?:-b|--cookie)\s+(?:'([^']*)'|"([^"]*)"|(\S+))""", raw)
        if found:
            value = next(group for group in found.groups() if group is not None).strip()
            if value:
                headers["cookie"] = value
    return headers


def curl_url(raw: str) -> str | None:
    match = _CURL_URL.search(raw)
    return match.group(1) if match else None


def pasted(ctx: Context, env: Sequence[str] = ()) -> str | None:
    """The raw pasted credential (providers.json "cookie", then env vars)."""
    if cookie_source(ctx) == "off":
        return None
    value = ctx.setting("cookie", env)
    return value if isinstance(value, str) and value.strip() else None


def has_required(header: str, required: Sequence[str]) -> bool:
    if not required:
        return True
    names = {name.lower() for name in cookie_pairs(header)}
    return any(name.lower() in names for name in required)


def cookie_header(ctx: Context, domains: Sequence[str], required: Sequence[str] = (), *, env: Sequence[str] = ()) -> str | None:
    """ctx.cookie(), but also taking the Cookie header out of a pasted cURL capture."""
    raw = pasted(ctx, env)
    if raw and is_curl(raw):
        header = curl_headers(raw).get("cookie")
        if header and has_required(header, required):
            return strip_cookie_prefix(header)
        return None
    return ctx.cookie(domains, required, env=env)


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
    if cookie_source(ctx) == "off":
        return []
    found: list[str] = []
    raw = pasted(ctx, env)
    if raw and is_bare(raw):
        found.append(raw.strip())
    else:
        header = cookie_header(ctx, domains, required, env=env)
        if header:
            found.append(header)
    token = ctx.secret(token_key, env=token_env)
    if token:
        found.append(token.strip())
    unique: list[str] = []
    for item in found:
        if item and item not in unique:
            unique.append(item)
    return unique


def cookie_value(header: str, names: Sequence[str]) -> tuple[str, str] | None:
    """The first of `names` present in a Cookie header (case-insensitive),
    reassembling a chunked cookie (name.0, name.1, …) when needed."""
    pairs: dict[str, tuple[str, str]] = {}
    for name, value in cookie_pairs(strip_cookie_prefix(header)).items():
        if value:
            pairs[name.lower()] = (name, value)
    for expected in names:
        direct = pairs.get(expected.lower())
        if direct:
            return direct
        chunks: dict[int, tuple[str, str]] = {}
        prefix = expected.lower() + "."
        for lowered, pair in pairs.items():
            suffix = lowered[len(prefix):] if lowered.startswith(prefix) else ""
            if suffix.isdigit():
                chunks[int(suffix)] = pair
        if chunks and sorted(chunks) == list(range(len(chunks))):
            first = chunks[0][0]
            return first[: first.rfind(".")], "".join(chunks[index][1] for index in range(len(chunks)))
    return None


def find_object(value: Any, predicate) -> dict[str, Any] | None:
    """Depth-first search for the first dict satisfying `predicate`."""
    if isinstance(value, dict):
        if predicate(value):
            return value
        children = list(value.values())
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_object(child, predicate)
        if found is not None:
            return found
    return None


def epoch(value: Any) -> Any:
    """An epoch in seconds or milliseconds (> 1e10 is ms), or the value as-is
    for ISO strings; None for zero/negative numbers."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        return value / 1000.0 if value > 10_000_000_000 else value
    return value
