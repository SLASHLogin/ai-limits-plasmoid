# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's tripo.js (https://github.com/steipete/CodexBar, MIT).
"""Tripo: available and reserved API credits.

GET /v3/account/balance with the key as a bearer token. `balance` is already
the available amount; `frozen` is a separate reservation for tasks in
progress, so it is not subtracted again. Both are credits, not money.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, error, failure, num, ok

SPEC = {
    "id": "tripo",
    "name": "Tripo",
    "shortName": "T",
    "symbol": "tripo-symbolic.svg",
    "url": "https://developers.tripo3d.ai/en/billing",
    "defaultDetail": "Add a Tripo API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or TRIPO_API_KEY",
    "source": "GET https://openapi.tripo3d.ai/v3/account/balance",
    "values": "Available credits, reserved credits",
    "icon": {"from": "Lobe Icons tripo.svg", "license": "MIT", "mark": "Tripo logo", "owner": "VAST"},
}

URL = "https://openapi.tripo3d.ai/v3/account/balance"


def credits(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        float(value)
    except OverflowError:
        return None
    return num(value)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("TRIPO_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if not response.ok:
        return failure(response, "Tripo balance request")
    body = response.data
    code = body.get("code") if isinstance(body, dict) else None
    if isinstance(code, bool) or not isinstance(code, int):
        return error("Tripo answered with an unrecognised response")
    if code != 0:
        return error(f"Tripo answered with code {code}")
    data = body.get("data")
    available = credits(data.get("balance")) if isinstance(data, dict) else None
    reserved = credits(data.get("frozen")) if isinstance(data, dict) else None
    if available is None or reserved is None:
        return error("Tripo answered with an unrecognised response")
    shown = f"{reserved:,.0f}" if float(reserved).is_integer() else f"{reserved:,.2f}"
    detail = f"{shown} reserved" if reserved else None
    return ok(balances=[balance("credits", "Credits", available, unit="credits")], detail=detail)
