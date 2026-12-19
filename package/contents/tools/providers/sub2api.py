# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's sub2api.js (https://github.com/steipete/CodexBar, MIT).
"""sub2api: a group API key's quota, subscription limits, and wallet balance.

/v1/usage on the user's own deployment answers in one of three modes: a
quota-limited key (total quota plus optional 5h/1d/7d rate limits), a
subscription group (daily/weekly/monthly spend limits), or a wallet group
(balance only).
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import Context, balance, dig, endpoint_url, error, failure, money, num, ok, unauthenticated, window

SPEC = {
    "id": "sub2api",
    "name": "sub2api",
    "shortName": "S",
    "symbol": "sub2api-symbolic.svg",
    "url": "https://github.com/Wei-Shaw/sub2api",
    "defaultDetail": "Add a sub2api group key and baseUrl to read usage",
    "auth": "api",
    "setup": "apiKey and baseUrl in providers.json, or SUB2API_API_KEY and SUB2API_BASE_URL",
    "source": "GET {baseUrl}/v1/usage",
    "values": "Key quota and 5h/1d/7d rate limits, or subscription day/week/month limits (USD); wallet balance",
    "icon": {"from": "Lobe Icons sub2api.svg", "license": "MIT", "mark": "Sub2API logo", "owner": "Sub2API project"},
}

RATE_MINUTES = {"5h": 300, "1d": 1440, "7d": 10080}
CURRENCY = re.compile(r"^[A-Za-z]{3}$")


def currency_of(unit: Any) -> str | None:
    return unit.strip().upper() if isinstance(unit, str) and CURRENCY.fullmatch(unit.strip()) else None


def usage_url(base: str) -> str:
    if not re.search(r"/v1(?:/usage)?$", base):
        base += "/v1"
    return base if base.endswith("/usage") else base + "/usage"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("SUB2API_API_KEY",))
    if not token:
        return None
    raw = ctx.setting("baseUrl", ("SUB2API_BASE_URL",))
    if not raw:
        return error("Set baseUrl to your sub2api deployment in providers.json")
    base = endpoint_url(raw, http="loopback")
    if base is None:
        return error("sub2api baseUrl must be HTTPS (HTTP only on loopback)")

    response = ctx.get(usage_url(base), bearer=token, params={"days": 30, "timezone": "UTC"}, timeout=15)
    rejected = "sub2api rejected the key; check it is active and assigned to a group"
    if response.status in (401, 403):
        return unauthenticated(rejected)
    if not response.ok:
        return failure(response, "sub2api usage request")
    data = response.data
    if not isinstance(data, dict):
        return error("sub2api answered without a usage object")
    if data.get("isValid") is False:
        return unauthenticated(rejected)

    quota = data.get("quota") if isinstance(data.get("quota"), dict) else None
    unit = data.get("unit") or dig(quota, "unit") or "USD"
    currency = currency_of(unit)

    rates = []
    raw_rates = data.get("rate_limits")
    for index, rate in enumerate(raw_rates if isinstance(raw_rates, list) else []):
        if not isinstance(rate, dict) or not isinstance(rate.get("window"), str):
            continue
        name = rate["window"].strip()
        if not name:
            continue
        rates.append((RATE_MINUTES.get(name.lower(), 10**9), index, window(
            f"rate-{name}", name.lower() if name.lower() in RATE_MINUTES else name,
            used=num(rate.get("used")), limit=num(rate.get("limit")), reset_at=rate.get("reset_at"), currency=currency)))
    windows = [item[2] for item in sorted(rates, key=lambda item: item[:2])]

    subscription = data.get("subscription")
    if isinstance(subscription, dict):
        for key, label in (("daily", "1d"), ("weekly", "7d"), ("monthly", "Month")):
            limit = num(subscription.get(f"{key}_limit_usd"))
            if limit and limit > 0:
                windows.append(window(key, label, used=num(subscription.get(f"{key}_usage_usd")), limit=limit, currency="USD"))
    elif quota:
        windows.append(window("quota", "Quota", used=num(quota.get("used")), limit=num(quota.get("limit")),
                              currency=currency_of(quota.get("unit") or unit)))

    wallet = None
    if num(data.get("balance"), allow_negative=True) is not None:
        wallet = balance("wallet", "Balance", data["balance"], currency, unit=None if currency else str(unit))

    parts = []
    if isinstance(data.get("planName"), str) and data["planName"].strip():
        parts.append(data["planName"].strip())
    today = num(dig(data, "usage", "today", "actual_cost"))
    if today is not None:
        parts.append(f"{money(today)} today")
    return ok(windows, balances=[wallet], detail=" · ".join(parts) or None, source_url=base)
