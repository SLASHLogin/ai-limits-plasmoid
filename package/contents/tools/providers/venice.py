# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's venice.js (https://github.com/steipete/CodexBar, MIT).
"""Venice: the API balance in DIEM and USD, and the DIEM epoch allocation.

/api/v1/billing/balance needs an Admin key. When it refuses the key, the key's
own balances come from /api/v1/api_keys/rate_limits instead, so inference
keys work too; that endpoint has no epoch allocation and no consumption
currency (Venice spends DIEM before USD). CodexBar's optional Web mode,
which reads subscription credits from a browser session, is not ported.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "venice",
    "name": "Venice",
    "shortName": "V",
    "symbol": "venice-symbolic.svg",
    "url": "https://venice.ai/settings/api",
    "defaultDetail": "Add a Venice API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or VENICE_API_KEY / VENICE_KEY",
    "source": "GET https://api.venice.ai/api/v1/billing/balance, "
    "or /api/v1/api_keys/rate_limits for non-admin keys",
    "values": "DIEM epoch allocation, DIEM and USD balances",
    "icon": {"from": "Lobe Icons venice.svg", "license": "MIT", "mark": "Venice logo", "owner": "Venice.ai"},
}

BASE = "https://api.venice.ai/api/v1"


class ParseError(Exception):
    pass


def optional(value: Any) -> float | int | None:
    if value is None or value == "":
        return None
    number = num(value, allow_negative=True)
    if number is None:
        raise ParseError
    return number


def key_balance(data: Any) -> dict[str, Any]:
    """rate_limits' answer, shaped like billing/balance's."""
    if not isinstance(data, dict) or not isinstance(data.get("balances"), dict):
        raise ParseError
    balances = data["balances"]
    diem = num(balances.get("DIEM"), allow_negative=True)
    usd = num(balances.get("USD"), allow_negative=True)
    currency = "DIEM" if diem is not None and diem > 0 else "USD" if usd is not None else None
    return {
        "canConsume": data.get("accessPermitted"),
        "consumptionCurrency": currency,
        "balances": {"diem": balances.get("DIEM"), "usd": balances.get("USD")},
        "diemEpochAllocation": None,
    }


def parse(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("canConsume"), bool):
        raise ParseError
    balances = payload.get("balances")
    if not isinstance(balances, dict):
        raise ParseError
    currency = payload.get("consumptionCurrency")
    if currency is not None and not isinstance(currency, str):
        raise ParseError
    currency = currency.upper() if currency else None
    diem = optional(balances.get("diem"))
    usd = optional(balances.get("usd"))
    allocation = optional(payload.get("diemEpochAllocation"))

    windows = []
    if currency != "USD" and diem is not None and allocation is not None and allocation > 0:
        windows.append(window("diem", "DIEM", remaining=max(0, min(diem, allocation)), limit=allocation))
    diem_balance = None if windows else balance("diem", "DIEM", diem, unit="DIEM")
    usd_balance = balance("usd", "USD", usd, "USD")
    # The currency Venice spends from first.
    ordered = [usd_balance, diem_balance] if currency == "USD" else [diem_balance, usd_balance]

    detail = None
    if not payload["canConsume"]:
        detail = "API calls blocked"
    elif not windows and not any(value is not None and value > 0 for value in (diem, usd)):
        detail = "No Venice API balance available"
    if diem is None and usd is None:
        return ok(windows, detail=detail or "No Venice API balance available")
    return ok(windows, balances=ordered, detail=detail)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("VENICE_API_KEY", "VENICE_KEY"))
    if not token:
        return None
    try:
        response = ctx.get(f"{BASE}/billing/balance", bearer=token)
        if response.ok:
            return parse(response.data)
        if response.status not in (401, 403):
            return failure(response, "Venice balance request")
        fallback = ctx.get(f"{BASE}/api_keys/rate_limits", bearer=token)
        if fallback.status in (401, 403):
            return unauthenticated("Venice rejected the API key; update it in providers.json")
        if not fallback.ok:
            return failure(fallback, "Venice key balance request")
        data = fallback.data.get("data") if isinstance(fallback.data, dict) else None
        return parse(key_balance(data))
    except ParseError:
        return error("Venice answered with an unrecognised balance")
