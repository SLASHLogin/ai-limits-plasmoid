# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's soniox.ts (https://github.com/steipete/CodexBar, MIT).
"""Soniox: the organization's monthly spend against its budget, and its prepaid balance.

Both come from the Organization API with an organization key. The monthly
budget is a spending cap resetting at the next UTC month; a zero budget is
no window. Invoice-billed organizations have no prepaid balance to show.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

from ._sdk import (
    Context,
    Response,
    balance,
    error,
    failure,
    forbidden,
    money,
    next_month_start,
    ok,
    unauthenticated,
    window,
)

SPEC = {
    "id": "soniox",
    "name": "Soniox",
    "shortName": "S",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.soniox.com",
    "defaultDetail": "Add a Soniox organization API key",
    "auth": "api",
    "setup": "apiKey (an Organization API key with Balance and spend, Usage and limits) in providers.json, "
             "or SONIOX_ORG_API_KEY",
    "source": "GET https://api.soniox.com/v1/organization/balance and /v1/organization/usage/monthly",
    "values": "Monthly spend against the organization budget (USD) and prepaid balance",
    "icon": None,
}

BASE = "https://api.soniox.com/v1/organization"
MONEY = re.compile(r"^-?\d+(?:\.\d+)?$")
MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


class Stop(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__()
        self.record = record


def dollars(value: Any, signed: bool = False) -> float | None:
    if not isinstance(value, str) or not MONEY.match(value.strip()):
        return None
    amount = float(value)
    if not math.isfinite(amount):
        return None
    return amount if signed or amount >= 0 else None


def get(ctx: Context, path: str, key: str) -> dict[str, Any]:
    response: Response = ctx.get(f"{BASE}/{path}", bearer=key)
    if response.status == 401 and not response.error:
        raise Stop(unauthenticated("Soniox rejected the organization API key"))
    if response.status == 403 and not response.error:
        raise Stop(forbidden("Soniox needs an organization key with Balance and spend, Usage and limits access"))
    if not response.ok:
        raise Stop(failure(response, "Soniox billing request"))
    if not isinstance(response.data, dict):
        raise Stop(error("Soniox returned invalid billing data"))
    return response.data


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("SONIOX_ORG_API_KEY",))
    if not key:
        return None
    try:
        billing = get(ctx, "balance", key)
        monthly = get(ctx, "usage/monthly", key)
    except Stop as stop:
        return stop.record
    available = dollars(billing.get("available_balance_usd"), signed=True)
    invoice = billing.get("invoice_billing_enabled")
    used = dollars(monthly.get("usage_usd"))
    budget = dollars(monthly.get("monthly_budget_usd"))
    month = MONTH.match(monthly.get("month")) if isinstance(monthly.get("month"), str) else None
    if available is None or not isinstance(invoice, bool) or used is None or budget is None or month is None:
        return error("Soniox returned invalid billing data")
    try:
        reset = next_month_start(datetime(int(month.group(1)), int(month.group(2)), 1, tzinfo=timezone.utc))
    except ValueError:
        return error("Soniox returned invalid billing data")

    budget_window = None
    if budget > 0:
        budget_window = window("budget", "Month", used=used, limit=budget, reset_at=reset.isoformat(), currency="USD")
    prepaid = None if invoice else balance("prepaid", "Prepaid", available, "USD")
    return ok([budget_window], balances=[prepaid], detail=f"{money(used)} this month")
