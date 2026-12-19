# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's sailresearch.ts (https://github.com/steipete/CodexBar, MIT).
"""Sail Research: the organization's credit balance and recent spend.

The Usage API reports money in fractional USD cents. The balance is the
organization's (not only this key's) and may be negative. Spend covers the
range Sail actually returned: Free organizations get 7 days even when 30 are
asked for. There is no allowance or reset, so no meter.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, balance, error, failure, money, ok, unknown

SPEC = {
    "id": "sailresearch",
    "name": "Sail Research",
    "shortName": "S",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://www.sailresearch.com",
    "defaultDetail": "Add a Sail Research API key to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or SAIL_API_KEY",
    "source": "GET https://api.sailresearch.com/v2/usage/summary?range=30d",
    "values": "Organization credit balance (USD) and spend over the last 30 days",
    "icon": None,
}

SUMMARY_URL = "https://api.sailresearch.com/v2/usage/summary"
UNRECOGNIZED = "Sail Research returned an unrecognized billing summary"
RANGES = {"1h": "last hour", "6h": "last 6h", "24h": "last 24h", "7d": "last 7d", "30d": "last 30d", "period": "this period"}


def _dollars(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except OverflowError:
        return None
    if not math.isfinite(numeric):
        return None
    return numeric / 100


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("SAIL_API_KEY",))
    if not token:
        return None
    response = ctx.get(SUMMARY_URL, params={"range": "30d"}, bearer=token)
    if response.status == 402:
        return error("Sail Research disabled this key: credits are exhausted")
    if response.status == 403:
        return failure(response) | {"detail": "Sail Research API key has no organization access"}
    if not response.ok:
        return failure(response, "Sail Research usage request")

    data = response.data
    if not isinstance(data, dict) or data.get("object") != "usage.summary" or not isinstance(data.get("available"), bool):
        return error(UNRECOGNIZED)
    if not data["available"]:
        return error("Sail Research billing data is unavailable")
    if not isinstance(data.get("has_metronome_customer"), bool):
        return error(UNRECOGNIZED)
    if not data["has_metronome_customer"]:
        return error("Sail Research organization has no billing account")
    if not isinstance(data.get("balance_unavailable"), bool):
        return error(UNRECOGNIZED)
    spend = _dollars(data, "period_spend")
    range_label = RANGES.get(data.get("effective_range")) if isinstance(data.get("effective_range"), str) else None
    if spend is None or spend < 0 or range_label is None:
        return error(UNRECOGNIZED)

    credits = None
    if not data["balance_unavailable"]:
        amount = _dollars(data, "balance")
        if amount is None:
            return error(UNRECOGNIZED)
        credits = balance("credits", "Credits", round(amount, 6), "USD")
    detail = f"{money(spend)} {range_label}"
    if credits is None:
        return unknown(f"Balance unavailable · {detail}")
    return ok(balances=[credits], detail=detail)
