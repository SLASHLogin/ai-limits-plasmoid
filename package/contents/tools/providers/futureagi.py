# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's futureagi.ts (https://github.com/steipete/CodexBar, MIT).
"""Future AGI: AI credits and gateway requests against the free allowances.

The usage overview needs both the API key and its secret key. Allowances are
free tiers, not hard caps: paid usage continues past them, so a meter can sit
at 100% while usage keeps growing. The billing period end is the reset.
Other meters the API returns (storage and the like) are not shown.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, error, failure, iso, money, ok, window

SPEC = {
    "id": "futureagi",
    "name": "Future AGI",
    "shortName": "F",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.futureagi.com",
    "defaultDetail": "Add a Future AGI API key and secret key to read usage",
    "auth": "api",
    "setup": "apiKey and secretKey in providers.json, or FI_API_KEY and FI_SECRET_KEY",
    "source": "GET https://api.futureagi.com/usage/v2/usage-overview/",
    "values": "AI credits and gateway requests against the free allowances, per billing period",
    "icon": None,
}

OVERVIEW_URL = "https://api.futureagi.com/usage/v2/usage-overview/"
UNRECOGNIZED = "Future AGI returned an unrecognized usage overview"
METERS = (("ai_credits", "Credits"), ("gateway_requests", "Requests"))


def _amount(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except OverflowError:
        return None
    if not math.isfinite(numeric) or numeric < 0:
        return None
    return value


def fetch(ctx: Context) -> dict[str, Any] | None:
    api_key = ctx.secret("apiKey", env=("FI_API_KEY",))
    if not api_key:
        return None
    secret_key = ctx.secret("secretKey", env=("FI_SECRET_KEY",))
    if not secret_key:
        return error("Future AGI needs the secretKey too (providers.json or FI_SECRET_KEY)")
    response = ctx.get(OVERVIEW_URL, headers={"X-Api-Key": api_key, "X-Secret-Key": secret_key})
    if not response.ok:
        return failure(response, "Future AGI usage request")

    body = response.data
    data = body.get("result") if isinstance(body, dict) and body.get("status") is True else None
    if not isinstance(data, dict) or not isinstance(data.get("dimensions"), list):
        return error(UNRECOGNIZED)
    start, end = iso(data.get("billing_period_start")), iso(data.get("billing_period_end"))
    dimensions = data["dimensions"]
    if not start or not end or end <= start or not 0 < len(dimensions) <= 16:
        return error(UNRECOGNIZED)

    meters: dict[str, tuple[float, float]] = {}
    for meter in dimensions:
        if not isinstance(meter, dict) or not isinstance(meter.get("key"), str) or meter["key"] in meters:
            return error(UNRECOGNIZED)
        used, allowance = _amount(meter.get("current_usage")), _amount(meter.get("free_allowance"))
        if used is None or allowance is None:
            return error(UNRECOGNIZED)
        meters[meter["key"]] = (used, allowance)

    windows = []
    for key, label in METERS:
        if key in meters and meters[key][1] > 0:
            used, allowance = meters[key]
            windows.append(window(key, label, used=used, limit=allowance, reset_at=end))

    parts = []
    plan = data.get("plan_display_name")
    if isinstance(plan, str) and plan.strip():
        parts.append(plan.strip())
    cost = _amount(data.get("total_estimated_cost"))
    if cost is not None:
        parts.append(f"{money(cost)} estimated")
    return ok(windows, detail=" · ".join(parts) or None)
