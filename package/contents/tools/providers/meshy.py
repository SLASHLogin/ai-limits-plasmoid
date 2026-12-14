# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's meshy.ts (https://github.com/steipete/CodexBar, MIT).
"""Meshy: the spendable credit balance of the key's account or team pool.

GET /openapi/v2/balance (v1 retires in March 2027). Only the integer balance
is read; it is not converted to money and no quota is inferred.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, error, failure, ok

SPEC = {
    "id": "meshy",
    "name": "Meshy",
    "shortName": "M",
    "symbol": "meshy-symbolic.svg",
    "url": "https://www.meshy.ai/settings/subscription",
    "defaultDetail": "Add a Meshy API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or MESHY_API_KEY",
    "source": "GET https://api.meshy.ai/openapi/v2/balance",
    "values": "Spendable credit balance",
    "icon": {"from": "Lobe Icons meshy.svg", "license": "MIT", "mark": "Meshy logo", "owner": "Meshy"},
}

BALANCE_URL = "https://api.meshy.ai/openapi/v2/balance"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("MESHY_API_KEY",))
    if not token:
        return None
    response = ctx.get(BALANCE_URL, bearer=token)
    if not response.ok:
        return failure(response, "Meshy balance request")
    value = response.data.get("balance") if isinstance(response.data, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return error("Meshy returned an unrecognized balance response")
    return ok(balances=[balance("credits", "Credits", value, unit="credits")])
