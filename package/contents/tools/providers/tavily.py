# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's tavily.js (https://github.com/steipete/CodexBar, MIT).
"""Tavily: account-plan and API-key credit usage.

GET /usage with the key as a bearer token. Tavily allows only ten such
requests per ten minutes per account, so a 429 is reported, not retried.
Monthly credits reset on the first of the month, but Tavily does not say in
which timezone, so no reset time is shown. A null key limit means the key
is unlimited: no window. Pay-as-you-go usage goes in the detail line.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, error, failure, ok, window

SPEC = {
    "id": "tavily",
    "name": "Tavily",
    "shortName": "T",
    "symbol": "tavily-symbolic.svg",
    "url": "https://app.tavily.com",
    "defaultDetail": "Add a Tavily API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or TAVILY_API_KEY",
    "source": "GET https://api.tavily.com/usage",
    "values": "Account plan credits, API key credits, pay-as-you-go credits used",
    "icon": {"from": "Lobe Icons tavily.svg", "license": "MIT", "mark": "Tavily logo", "owner": "Tavily"},
}

URL = "https://api.tavily.com/usage"


class ParseError(Exception):
    pass


def count(value: Any, optional: bool = False) -> int | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 2**53 - 1:
        raise ParseError
    return value


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("TAVILY_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if not response.ok:
        return failure(response, "Tavily usage request")
    data = response.data
    try:
        if not isinstance(data, dict) or not isinstance(data.get("account"), dict) or not isinstance(data.get("key"), dict):
            raise ParseError
        account, key = data["account"], data["key"]
        plan_used, plan_limit = count(account.get("plan_usage")), count(account.get("plan_limit"))
        key_used, key_limit = count(key.get("usage")), count(key.get("limit"), optional=True)
        paygo_used = paygo_limit = None
        if "paygo_usage" in account or "paygo_limit" in account:
            paygo_used = count(account.get("paygo_usage"))
            paygo_limit = count(account.get("paygo_limit"), optional=True)
        plan = account.get("current_plan")
        if plan is not None and (not isinstance(plan, str) or not plan.strip() or len(plan) > 120):
            raise ParseError
    except ParseError:
        return error("Tavily answered with unrecognised credit usage")

    windows = [
        window("plan", "Plan", used=plan_used, limit=plan_limit),
        window("key", "Key", used=key_used, limit=key_limit),
    ]
    parts = [plan.strip()] if plan else []
    if paygo_used is not None:
        parts.append(f"Pay-go {paygo_used:,}" + (f" / {paygo_limit:,}" if paygo_limit is not None else "") + " credits")
    return ok(windows, detail=" · ".join(parts) or None)
