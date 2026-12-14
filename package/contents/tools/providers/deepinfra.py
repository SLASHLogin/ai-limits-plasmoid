# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's deepinfra.js (https://github.com/steipete/CodexBar, MIT).
"""DeepInfra: prepaid balance, this month's spend, and the spending limit.

DeepInfra keeps prepaid funds as a negative `stripe_balance`; spend not yet
settled (`recent`) is added to it, so the balance shown is what is left after
that spend. A positive result is money owed and is shown as a negative
balance. The usage endpoint reports the month's cost in cents.
"""

from __future__ import annotations

from typing import Any

from ._b2 import money
from ._sdk import Context, balance, dig, error, failure, num, ok, window

SPEC = {
    "id": "deepinfra",
    "name": "DeepInfra",
    "shortName": "D",
    "symbol": "deepinfra-symbolic.svg",
    "url": "https://deepinfra.com/dash/billing",
    "defaultDetail": "Add a DeepInfra API key to read billing",
    "auth": "api",
    "setup": "apiKey in providers.json, or DEEPINFRA_API_KEY / DEEPINFRA_TOKEN",
    "source": "GET https://api.deepinfra.com/payment/checklist?compute_owed=true and /payment/usage?from=current",
    "values": "Prepaid balance (USD), billing-cycle spend against the spending limit, month's spend",
    "icon": {"from": "Lobe Icons deepinfra.svg", "license": "MIT", "mark": "DeepInfra logo", "owner": "DeepInfra"},
}

BASE = "https://api.deepinfra.com/payment"


def finite(value: Any) -> float | int | None:
    """A JSON number only: DeepInfra's billing fields are never strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return num(value, allow_negative=True)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("DEEPINFRA_API_KEY", "DEEPINFRA_TOKEN"))
    if not token:
        return None
    checklist_response = ctx.get(f"{BASE}/checklist", params={"compute_owed": "true"}, bearer=token, timeout=30)
    if not checklist_response.ok:
        return failure(checklist_response, "DeepInfra billing request")
    usage_response = ctx.get(f"{BASE}/usage", params={"from": "current"}, bearer=token, timeout=30)
    if not usage_response.ok:
        return failure(usage_response, "DeepInfra usage request")

    checklist = checklist_response.data
    months = dig(usage_response.data, "months")
    unrecognised = error("DeepInfra answered with unrecognised billing data")
    if not isinstance(checklist, dict) or not isinstance(months, list):
        return unrecognised
    stripe = finite(checklist.get("stripe_balance"))
    recent = finite(checklist.get("recent"))
    if stripe is None or recent is None:
        return unrecognised
    recent = max(0, recent)
    owed = stripe + recent
    if not isinstance(owed, (int, float)) or abs(owed) == float("inf"):
        return unrecognised
    suspended = checklist.get("suspended")
    if suspended is not None and not isinstance(suspended, bool):
        return unrecognised
    limit = checklist.get("limit")
    if limit is not None and finite(limit) is None:
        return unrecognised
    month_cost = recent
    if months:
        costs = [finite(dig(month, "total_cost")) for month in months]
        if any(cost is None for cost in costs) or not all(isinstance(dig(m, "period"), str) for m in months):
            return unrecognised
        month_cost = max(0, costs[-1] / 100)

    parts = []
    if suspended:
        reason = checklist.get("suspend_reason")
        reason = reason.strip() if isinstance(reason, str) else ""
        parts.append(f"Suspended: {reason}" if reason else "Suspended")
    parts.append(f"{money(month_cost)} this month")

    cycle = None
    if limit is not None and limit > 0:
        cycle = window("cycle", "Cycle", used=recent, limit=limit, currency="USD")
    # Owed money is a negative balance; prepaid money a positive one. Both
    # inputs are dollar amounts, so the sum is rounded back to cents.
    available = round(-owed, 2) + 0.0
    return ok([cycle], balances=[balance("balance", "Balance", available, "USD")], detail=" · ".join(parts))
