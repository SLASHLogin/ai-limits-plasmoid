# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's zoommate.ts (https://github.com/steipete/CodexBar, MIT).
"""ZoomMate: AI credits used against the budget cap.

The Zoom session cookies mint a short-lived bearer token at the same
cookie-to-token bootstrap ZoomMate's web app uses (login/?continue=…, field
"nak"); the token then reads credits/status. ai.zoom.us and zoommate.zoom.us
serve the same API, so a non-auth failure on one is retried on the other.
A cURL capture of the credits/status request may be pasted instead; its
Authorization header is used as is.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from ._web import cookie_header, curl_headers, curl_url, is_curl, pasted
from ._sdk import BROWSER_UA, Context, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "zoommate",
    "name": "ZoomMate",
    "shortName": "Z",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://zoommate.zoom.us/#/?settings=credit-usage",
    "defaultDetail": "Sign in to zoommate.zoom.us to read credits",
    "auth": "web",
    "setup": "cookie in providers.json (Zoom Cookie header, or a cURL capture of the credits/status request), "
             "or browser cookies",
    "source": "GET https://ai.zoom.us/ai-computer/api/v1/login/ (token mint), then /credits/status",
    "values": "Credits used against the budget cap",
    "icon": None,
}

HOSTS = ("ai.zoom.us", "zoommate.zoom.us")
STATUS_PATH = "/ai-computer/api/v1/credits/status"
LOGIN = "login/?continue=https%3A%2F%2Fzoommate.zoom.us%2F"
FORWARDED = ("authorization", "cookie", "user-agent", "accept", "accept-language",
             "sec-fetch-dest", "sec-fetch-mode", "sec-fetch-site")


class Rejected(Exception):
    pass


class Invalid(Exception):
    pass


class Unavailable(Exception):
    def __init__(self, response: Any) -> None:
        super().__init__(str(response.status))
        self.response = response


def capture(raw: str) -> tuple[str, dict[str, str]] | None:
    """(host, forwarded headers) of a cURL capture of the HTTPS credits/status request."""
    try:
        url = urlparse(curl_url(raw) or "")
        port = url.port
    except ValueError:
        return None
    host = (url.hostname or "").lower()
    if (url.scheme != "https" or host not in HOSTS or port is not None or url.username is not None
            or url.password is not None or url.params or url.query or url.fragment or url.path != STATUS_PATH):
        return None
    headers = {name: value for name, value in curl_headers(raw).items() if name in FORWARDED}
    return (host, headers) if headers.get("authorization") else None


def bearer(token: str) -> str:
    token = token.strip()
    return token if token.lower().startswith("bearer ") else f"Bearer {token}"


def fetch(ctx: Context) -> dict[str, Any] | None:
    if ctx.cookie_source() == "off":
        return None
    raw = pasted(ctx)
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent": BROWSER_UA,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
    }
    hosts = list(HOSTS)
    token = None
    if raw and is_curl(raw):
        captured = capture(raw)
        if captured is None:
            return unauthenticated("Paste a cURL capture of the HTTPS ZoomMate credits/status request")
        host, forwarded = captured
        token = forwarded.pop("authorization")
        for name, value in forwarded.items():
            headers["-".join(part.capitalize() for part in name.split("-"))] = value
        hosts = [host] + [other for other in HOSTS if other != host]
    else:
        cookie = cookie_header(ctx, ["zoom.us", "ai.zoom.us", "zoommate.zoom.us"])
        if not cookie:
            return None
        headers["Cookie"] = cookie
    headers["Origin"] = "https://zoommate.zoom.us"
    headers["Referer"] = "https://zoommate.zoom.us"

    def request(host: str, path: str, auth: str | None = None) -> dict[str, Any]:
        sent = dict(headers)
        if auth:
            sent["Authorization"] = bearer(auth)
        response = ctx.get(f"https://{host}/ai-computer/api/v1/{path}", headers=sent)
        if response.status in (401, 403):
            raise Rejected()
        if response.status != 200:
            raise Unavailable(response)
        data = response.data.get("data") if isinstance(response.data, dict) else None
        if not isinstance(data, dict):
            raise Invalid("missing data object")
        return data

    def failover(path: str, auth: str | None = None) -> dict[str, Any]:
        last = None
        for host in hosts:
            try:
                return request(host, path, auth)
            except Unavailable as problem:
                last = problem
        raise last

    try:
        if token is None:
            login = failover(LOGIN)
            token = login.get("nak") if isinstance(login.get("nak"), str) and login["nak"].strip() else None
            if not token:
                raise Invalid("missing nak in the login bootstrap")
        status = failover("credits/status", token).get("credit_status")
        if not isinstance(status, dict):
            raise Invalid("missing credit_status object")
    except Rejected:
        return unauthenticated("ZoomMate rejected the session; sign in again or paste a fresh capture")
    except Unavailable as problem:
        return failure(problem.response, "ZoomMate request")
    except Invalid as problem:
        return error(f"Could not parse ZoomMate usage: {problem}")

    cap = num(status.get("budget_cap"))
    used = num(status.get("used_credit"))
    if status.get("is_unlimited") is True or cap == 0:
        return ok(detail="Unlimited credits")
    if cap is None:
        return error("ZoomMate credit status has no budget cap")
    if used is None:
        return error("ZoomMate credit status has no used credits")
    cycle_end = num(status.get("cycle_end_date"))
    return ok([window("credits", "Credits", used=used, limit=cap, reset_at=cycle_end or None)])
