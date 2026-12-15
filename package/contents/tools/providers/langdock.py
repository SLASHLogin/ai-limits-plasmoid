# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's langdock.ts (https://github.com/steipete/CodexBar, MIT).
"""Langdock: the personal 5-hour and weekly included-usage percentages.

One tRPC call, usageSettings.getPersonalUsage, on app.langdock.com with the
auth_token session cookie. CodexBar reads that cookie from one chosen macOS
browser profile; here it comes from a pasted Cookie header or the opt-in
browser import.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from ._web import cookie_header
from ._sdk import Context, dig, error, failure, forbidden, num, ok, rate_limited, unauthenticated, window

SPEC = {
    "id": "langdock",
    "name": "Langdock",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.langdock.com/settings/account/usage",
    "defaultDetail": "Sign in to app.langdock.com to read usage",
    "auth": "web",
    "setup": "cookie in providers.json (app.langdock.com Cookie header with auth_token), or browser cookies",
    "source": "GET https://app.langdock.com/api/trpc/usageSettings.getPersonalUsage",
    "values": "5-hour and weekly included usage (percent)",
    "icon": None,
}

URL = "https://app.langdock.com/api/trpc/usageSettings.getPersonalUsage"
INPUT = json.dumps({"0": {"json": None, "meta": {"values": ["undefined"], "v": 1}}}, separators=(",", ":"))
EXPIRED = "Langdock session expired; sign in again or paste a fresh cookie"


def denied(code: str) -> dict[str, Any]:
    if code == "UNAUTHORIZED":
        return unauthenticated(EXPIRED)
    if code == "FORBIDDEN":
        return forbidden("Langdock denied access to personal usage")
    if code == "TOO_MANY_REQUESTS":
        return rate_limited("Langdock usage requests are rate limited")
    if code in ("INTERNAL_SERVER_ERROR", "TIMEOUT"):
        return error("Langdock personal usage is temporarily unavailable")
    return error("Langdock rejected the personal usage request")


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = cookie_header(ctx, ["app.langdock.com", "langdock.com"], ["auth_token"])
    if not cookie:
        return None
    response = ctx.get(
        f"{URL}?batch=1&input={quote(INPUT, safe='')}",
        headers={"Cookie": cookie, "Accept": "application/json",
                 "Referer": "https://app.langdock.com/settings/account/usage"},
    )
    if response.status == 401:
        return unauthenticated(EXPIRED)
    if not response.ok:
        return failure(response, "Langdock usage request")
    data = response.data
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return error("Langdock returned an unexpected personal usage response")
    envelope = data[0]
    if envelope.get("error") is not None:
        code = dig(envelope, "error", "json", "data", "code")
        return denied(code) if isinstance(code, str) and code else error("Langdock returned an unexpected error")
    payload = dig(envelope, "result", "data", "json")
    if not isinstance(payload, dict):
        return error("Langdock returned an unexpected personal usage response")
    plan = payload.get("planUsage")
    if payload.get("hasIncludedUsageLimits") is False or plan is None:
        return ok(detail="No included usage limits")
    if not isinstance(plan, dict) or not isinstance(plan.get("sessionUsageLimitsEnabled"), bool):
        return error("Langdock returned an unexpected personal usage response")
    weekly = num(plan.get("weeklyUsagePercent"))
    session = num(plan.get("sessionUsagePercent")) if plan["sessionUsageLimitsEnabled"] else None
    if weekly is None or (plan["sessionUsageLimitsEnabled"] and session is None):
        return error("Langdock returned an unexpected usage percentage")
    windows = []
    if session is not None:
        windows.append(window("session", "5h", used_percent=session, reset_at=plan.get("sessionResetsAt")))
    windows.append(window("weekly", "7d", used_percent=weekly, reset_at=plan.get("weeklyResetsAt")))
    return ok(windows)
