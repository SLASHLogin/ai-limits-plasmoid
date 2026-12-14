# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's devpass.ts (https://github.com/steipete/CodexBar, MIT).
"""DevPass: LLM Gateway plan credits and the premium weekly allowance.

/v1/key on api.llmgateway.io answers a regular gateway key with the
organization's billing-cycle plan credits, the premium window (seven days
from the first premium request), and the key's own all-time spend and
optional spending limit. Allowances come from the response, not a price list.
"""

from __future__ import annotations

from typing import Any

from ._b3 import usd
from ._sdk import Context, dig, error, failure, forbidden, num, ok, window

SPEC = {
    "id": "devpass",
    "name": "DevPass",
    "shortName": "D",
    "symbol": "devpass-symbolic.svg",
    "url": "https://llmgateway.io/dashboard",
    "defaultDetail": "Add an LLM Gateway API key to read DevPass credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or DEVPASS_API_KEY",
    "source": "GET https://api.llmgateway.io/v1/key",
    "values": "Plan cycle credits and premium 7d allowance (USD); key spending limit",
    "icon": {"from": "Lobe Icons llmgateway.svg", "license": "MIT", "mark": "LLM Gateway logo", "owner": "LLM Gateway"},
}

PLANS = ("none", "lite", "pro", "max")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("DEVPASS_API_KEY",))
    if not token:
        return None
    response = ctx.get("https://api.llmgateway.io/v1/key", bearer=token)
    if response.status == 403:
        return forbidden("DevPass needs a regular gateway API key")
    if not response.ok:
        return failure(response, "DevPass key request")
    data = dig(response.data, "data")
    plan = dig(data, "devPlan")
    if plan not in PLANS:
        return error("DevPass answered with an unrecognized usage format")

    key_used, key_limit = num(data.get("usage")), num(data.get("limit"))
    if key_used is None or (data.get("limit") is not None and key_limit is None):
        return error("DevPass answered with malformed amounts")
    key = window("key", "Key", used=key_used, limit=key_limit, currency="USD") if key_limit else None
    if plan == "none":
        return ok([key], detail=f"Pay as you go · {usd(key_used)} key spend")

    amounts = [num(data.get(name)) for name in ("devPlanCreditsUsed", "devPlanCreditsLimit",
                                                "devPlanPremiumCreditsUsed", "devPlanPremiumWeeklyLimit")]
    if any(value is None for value in amounts):
        return error("DevPass answered with malformed amounts")
    used, limit, weekly_used, weekly_limit = amounts
    windows = [
        window("plan", "Plan", used=used, limit=limit, currency="USD"),
        # An inactive premium window has no reset date until the next premium request.
        window("premium", "Premium 7d", used=weekly_used, limit=weekly_limit,
               reset_at=data.get("devPlanPremiumWeekResetsAt"), currency="USD"),
        key,
    ]
    return ok(windows, detail=f"DevPass {plan.capitalize()}")
