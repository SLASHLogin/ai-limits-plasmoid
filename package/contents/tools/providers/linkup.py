# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's linkup.js (https://github.com/steipete/CodexBar, MIT).
"""Linkup: the prepaid credit balance, in USD.

GET /v1/credits/balance with the key as a bearer token. Eligible accounts
are topped back up to $20 a month, but the endpoint reports neither the
eligibility nor the top-up date, so no allowance or reset is shown.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, balance, error, failure, ok

SPEC = {
    "id": "linkup",
    "name": "Linkup",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.linkup.so/organization/billing",
    "defaultDetail": "Add a Linkup API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or LINKUP_API_KEY",
    "source": "GET https://api.linkup.so/v1/credits/balance",
    "values": "Credit balance (USD)",
    "icon": None,
}

URL = "https://api.linkup.so/v1/credits/balance"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("LINKUP_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if not response.ok:
        return failure(response, "Linkup balance request")
    data = response.data
    value = data.get("balance") if isinstance(data, dict) else None
    try:
        finite = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))
    except OverflowError:
        finite = False
    if not finite:
        return error("Linkup answered with an unrecognised credit balance")
    return ok(balances=[balance("credits", "Credits", value, "USD")])
