# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's neuralwatt.js (https://github.com/steipete/CodexBar, MIT).
"""Neuralwatt: the subscription's kWh allowance, the key's spending
allowance, and the prepaid USD credit balance.

GET /v1/quota answers all three. Prepaid credits do not reset; they are a
balance. The subscription's kWh allowance resets at the period end, and a
key may carry its own spending allowance.
"""

from __future__ import annotations

from typing import Any

from ._sdk import (
    Context,
    balance,
    endpoint_setting,
    error,
    failure,
    iso,
    money,
    num,
    ok,
    split_query,
    title_case,
    unauthenticated,
    window,
)

SPEC = {
    "id": "neuralwatt",
    "name": "Neuralwatt",
    "shortName": "N",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://portal.neuralwatt.com/dashboard",
    "defaultDetail": "Add a Neuralwatt API key to read the quota",
    "auth": "api",
    "setup": "apiKey in providers.json, or NEURALWATT_API_KEY; optional baseUrl or NEURALWATT_API_URL (HTTPS)",
    "source": "GET https://api.neuralwatt.com/v1/quota",
    "values": "Subscription kWh allowance, key spending allowance, prepaid credit balance (USD), month's spend",
    "icon": None,
}

DEFAULT_BASE = "https://api.neuralwatt.com"


class ParseError(Exception):
    pass


def section(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ParseError
    return value


def typed(record: dict[str, Any], name: str, kind: type) -> Any:
    value = record.get(name)
    if value is None:
        return None
    if kind is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or num(value, allow_negative=True) is None:
            raise ParseError
        return value
    if not isinstance(value, kind):
        raise ParseError
    return value


def nonnegative(value: Any) -> Any:
    return value if value is not None and value >= 0 else None


def positive(value: Any) -> Any:
    return value if value is not None and value > 0 else None


def parse(root: Any) -> dict[str, Any]:
    if not isinstance(root, dict):
        raise ParseError
    if root.get("balance") is None:
        raise ParseError
    credit = section(root.get("balance"))
    subscription = section(root.get("subscription"))
    allowance = section(section(root.get("key")).get("allowance"))
    month = section(section(root.get("usage")).get("current_month"))

    remaining = nonnegative(typed(credit, "credits_remaining_usd", float))
    used = nonnegative(typed(credit, "credits_used_usd", float))
    total = positive(typed(credit, "total_credits_usd", float))
    if remaining is None and used is None and total is None:
        raise ParseError
    if remaining is None and total is not None and used is not None:
        remaining = max(0, total - used)
    method = typed(credit, "accounting_method", str)

    included = positive(typed(subscription, "kwh_included", float))
    kwh_used = nonnegative(typed(subscription, "kwh_used", float))
    kwh_left = nonnegative(typed(subscription, "kwh_remaining", float))
    if included is None and kwh_used is not None and kwh_left is not None:
        included = positive(kwh_used + kwh_left)
    if kwh_used is None and included is not None and kwh_left is not None:
        kwh_used = max(0, included - kwh_left)
    period_end = typed(subscription, "current_period_end", str)
    if period_end is not None and iso(period_end) is None:
        raise ParseError
    plan = typed(subscription, "plan", str)

    blocked = typed(allowance, "blocked", bool)
    spent = typed(allowance, "spent_usd", float)
    cap = typed(allowance, "limit_usd", float)
    month_cost = nonnegative(typed(month, "cost_usd", float))

    windows = [window("kwh", "kWh", used=kwh_used, limit=included, reset_at=period_end)]
    if blocked:
        windows.append(window("key", "Key", used_percent=100))
    elif spent is not None and cap is not None and cap > 0:
        windows.append(window("key", "Key", used=max(0, spent), limit=cap, currency="USD"))

    parts = []
    if plan and plan.strip():
        parts.append(f"{title_case(plan)} plan")
    elif method:
        parts.append(title_case(method))
    if month_cost is not None:
        parts.append(f"{money(month_cost)} this month")
    return ok(windows, balances=[balance("credits", "Credits", remaining, "USD")], detail=" · ".join(parts) or None)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("NEURALWATT_API_KEY",))
    if not token:
        return None
    configured = endpoint_setting(ctx, "baseUrl", ("NEURALWATT_API_URL",), DEFAULT_BASE, bare_host=True, query=True)
    if configured is None:
        return error("Neuralwatt baseUrl must use HTTPS")
    base, rest = split_query(configured)
    url = f"{base}{'' if base.endswith('/v1') else '/v1'}/quota{rest}"
    response = ctx.get(url, bearer=token, timeout=15)
    if response.status in (401, 403):
        return unauthenticated("Neuralwatt rejected the API key; update it in providers.json")
    if not response.ok:
        return failure(response, "Neuralwatt quota request")
    try:
        return parse(response.data)
    except ParseError:
        return error("Neuralwatt answered with unrecognised quota data")
