# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's GroqConsoleFetcher.swift, GroqConsoleStytch.swift and
# GroqUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Groq: organization spend from the console, or Enterprise Prometheus rates.

Groq has no quota to divide by, so this provider reports spend, in detail.
The console path exchanges the long-lived stytch_session cookie for a fresh
session JWT at Groq's Stytch B2B endpoint (falling back to the short-lived
stytch_session_jwt), reads the organization id from the JWT's routing claim,
and sums /platform/v1/organizations/{org}/activity over the last 30 days.
Without a session, an Enterprise API key reads request and token rates from
the Prometheus metrics API; standard keys get 404 there.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlsplit

from ._web import cookie_header
from ._sdk import Context, cookie_pairs, dig, endpoint_setting, error, failure, money, num, ok, unauthenticated

SPEC = {
    "id": "groq",
    "name": "Groq",
    "shortName": "G",
    "symbol": "groq-symbolic.svg",
    "url": "https://console.groq.com/dashboard/usage",
    "defaultDetail": "Sign in to console.groq.com to read spend",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header with stytch_session), GROQ_SESSION_TOKEN or GROQ_SESSION_JWT, "
             "or browser cookies; Enterprise: apiKey or GROQ_API_KEY. source: \"web\" or \"api\" pins one",
    "source": "Stytch session refresh, then GET https://api.groq.com/platform/v1/organizations/{org}/activity; "
              "or GET https://api.groq.com/v1/metrics/prometheus/api/v1/query",
    "values": "Spend over the last 30 days (USD); Enterprise: requests and tokens per minute",
    "icon": {"from": "Lobe Icons groq.svg", "license": "MIT", "mark": "Groq logo", "owner": "Groq, Inc."},
}

API = "https://api.groq.com/v1"
STYTCH = "https://api.stytchb2b.groq.com"
# Groq's publishable Stytch B2B token, the one its console web app uses.
STYTCH_PUBLIC_TOKEN = "public-token-live-58df57a9-a1f5-4066-bc0c-2ff942db684f"
CONSOLE = "https://console.groq.com"
SDK_CLIENT = base64.b64encode(
    b'{"app":{"identifier":"console.groq.com"},"sdk":{"identifier":"Stytch.js Javascript SDK","version":"5.43.0"}}'
).decode()
HISTORY_DAYS = 30


def https_base(ctx: Context, key: str, env: str, default: str) -> str | None:
    """An endpoint override, under the same check the other API-key modules
    use: HTTPS or a bare host meaning HTTPS. None for anything else, so a bad
    override fails instead of sending the session or key to Groq's host."""
    return endpoint_setting(ctx, key, (env,), default, bare_host=True)


def overrides_valid(ctx: Context) -> bool:
    return https_base(ctx, "stytchUrl", "GROQ_STYTCH_URL", STYTCH) is not None \
        and https_base(ctx, "apiUrl", "GROQ_API_URL", API) is not None


ORG_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def organization_id(jwt: str) -> str | None:
    parts = jwt.split(".")
    if len(parts) < 2:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, TypeError):
        return None
    for candidate in (dig(payload, "https://groq.com/organization", "id"),
                      dig(payload, "https://stytch.com/organization", "slug")):
        if isinstance(candidate, str) and candidate not in (".", "..") and ORG_SEGMENT.fullmatch(candidate):
            return candidate
    return None


def session(ctx: Context) -> tuple[str | None, str | None]:
    """(opaque stytch_session, stytch_session_jwt) from env or cookies."""
    token = ctx.secret("sessionToken", env=("GROQ_SESSION_TOKEN",))
    jwt = ctx.secret("sessionJwt", env=("GROQ_SESSION_JWT",))
    if token or jwt:
        return token, jwt
    header = cookie_header(ctx, ["groq.com", "console.groq.com"], ["stytch_session", "stytch_session_jwt"])
    if not header:
        return None, None
    pairs = cookie_pairs(header)
    return pairs.get("stytch_session") or None, pairs.get("stytch_session_jwt") or None


def refresh_jwt(ctx: Context, token: str) -> tuple[str | None, Any]:
    """A fresh session JWT for the opaque token, or (None, failed response)."""
    public = ctx.setting("stytchPublicToken", ("GROQ_STYTCH_PUBLIC_TOKEN",), STYTCH_PUBLIC_TOKEN)
    base = https_base(ctx, "stytchUrl", "GROQ_STYTCH_URL", STYTCH)
    credential = base64.b64encode(f"{public}:{token}".encode()).decode()
    response = ctx.post(
        f"{base}/sdk/v1/b2b/sessions/authenticate",
        json_body={"session_token": token, "session_duration_minutes": 30},
        headers={
            "Authorization": f"Basic {credential}",
            "Origin": CONSOLE,
            "X-SDK-Parent-Host": CONSOLE,
            "X-SDK-Client": SDK_CLIENT,
        },
    )
    if not response.ok:
        return None, response
    jwt = dig(response.data, "data", "session_jwt")
    if isinstance(jwt, str) and jwt.strip():
        return jwt.strip(), response
    # Stytch now often leaves the body empty and sets the JWT as a cookie.
    match = re.search(r"stytch_session_jwt=([^;,\s]+)", response.header("Set-Cookie") or "")
    return (match.group(1), response) if match else (None, response)


def console(ctx: Context, token: str | None, jwt: str | None) -> dict[str, Any]:
    if token:
        fresh, response = refresh_jwt(ctx, token)
        if fresh:
            jwt = fresh
        elif not jwt:
            if response.ok:
                return error("Groq's session refresh answered without a session JWT")
            if response.status in (401, 403):
                return unauthenticated("Groq console session expired; sign in at console.groq.com again")
            return failure(response, "Groq session refresh")
    org = organization_id(jwt or "")
    if not org:
        return unauthenticated("Groq session token lacks the organization claim")
    now = ctx.now().astimezone(timezone.utc)
    today = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    start, end = today - timedelta(days=HISTORY_DAYS - 1), today + timedelta(days=1)
    base = https_base(ctx, "apiUrl", "GROQ_API_URL", API)
    host = "https://" + urlsplit(base).netloc
    response = ctx.get(
        f"{host}/platform/v1/organizations/{quote(org, safe='')}/activity",
        params={"start_date": int(start.timestamp()), "end_date": int(end.timestamp())},
        bearer=jwt,
    )
    if response.status in (401, 403):
        return unauthenticated("Groq console session expired; sign in at console.groq.com again")
    if not response.ok:
        return failure(response, "Groq activity request")
    rows = dig(response.data, "data")
    if not isinstance(rows, list):
        return error("Groq activity answer has no data rows")
    spend = 0.0
    for row in rows:
        if not isinstance(row, dict):
            return error("Groq activity rows lack numeric cost")
        cost = num(row.get("cost"))
        if cost is None:
            return error("Groq activity rows lack numeric cost")
        spend += cost
    return ok(detail=f"{money(spend)} in {HISTORY_DAYS} days")


def prometheus(ctx: Context, key: str) -> dict[str, Any]:
    base = https_base(ctx, "apiUrl", "GROQ_API_URL", API) + "/metrics/prometheus/api/v1/query"
    rates = []
    for query in ("sum(model_project_id_status_code:requests:rate5m)",
                  "sum(model_project_id:tokens_in:rate5m)",
                  "sum(model_project_id:tokens_out:rate5m)"):
        response = ctx.get(base, params={"query": query}, bearer=key)
        if response.status == 404:
            return ok(detail="Usage metrics need a Groq Enterprise key")
        if not response.ok:
            return failure(response, "Groq metrics request")
        data = response.data if isinstance(response.data, dict) else {}
        if data.get("status") != "success" or not isinstance(dig(data, "data", "result"), list):
            return error("Groq metrics query failed")
        total = 0.0
        for series in data["data"]["result"]:
            value = dig(series, "value", 1)
            sample = num(value)
            if sample is None:
                return error("Groq metrics returned an invalid sample")
            total += sample
        rates.append(total * 60)

    def rate(value: float) -> str:
        return f"{value:.0f}" if value >= 100 else f"{value:.1f}" if value >= 10 else f"{value:.2f}"

    return ok(detail=f"{rate(rates[0])} req/min · {rate(rates[1] + rates[2])} tok/min")


def fetch(ctx: Context) -> dict[str, Any] | None:
    mode = str(ctx.config.get("source", "auto")).strip().lower()
    token = jwt = None
    if mode != "api" and ctx.cookie_source() != "off":
        token, jwt = session(ctx)
    key = ctx.secret("apiKey", env=("GROQ_API_KEY",)) if mode != "web" and not (token or jwt) else None
    if (token or jwt or key) and not overrides_valid(ctx):
        return error("GROQ_API_URL and GROQ_STYTCH_URL must be HTTPS URLs")
    if token or jwt:
        return console(ctx, token, jwt)
    if key:
        return prometheus(ctx, key)
    return None
