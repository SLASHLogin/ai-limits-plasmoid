# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's sofya.ts (https://github.com/steipete/CodexBar, MIT).
"""Sofya: the account's available, plan, and purchased credits.

GET /v1/auth/me with the API key. The pools are shown separately as Sofya
reports them; there is no allowance to divide by, so no meter. Other fields
in the response (key, email, username) are ignored.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, balance, error, failure, ok

SPEC = {
    "id": "sofya",
    "name": "Sofya",
    "shortName": "S",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://sofya.co",
    "defaultDetail": "Add a Sofya API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or SOFYA_API_KEY",
    "source": "GET https://sofya.co/v1/auth/me",
    "values": "Available, plan, and purchased credits",
    "icon": None,
}

ME_URL = "https://sofya.co/v1/auth/me"
UNRECOGNIZED = "Sofya returned an unrecognized account credit response"
POOLS = (("credits", "Credits"), ("plan_credits", "Plan"), ("purchased_credits", "Purchased"))


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("SOFYA_API_KEY",))
    if not token:
        return None
    response = ctx.get(ME_URL, bearer=token)
    if not response.ok:
        return failure(response, "Sofya account request")
    data = response.data
    if not isinstance(data, dict):
        return error(UNRECOGNIZED)

    balances = []
    for key, label in POOLS:
        value = data.get(key)
        if value is None:
            continue
        try:
            finite = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))
        except OverflowError:
            finite = False
        if not finite or value < 0:
            return error(UNRECOGNIZED)
        balances.append(balance(key, label, value, unit="credits"))
    if not balances:
        return error(UNRECOGNIZED)
    free = data.get("is_free_tier")
    if free is not None and not isinstance(free, bool):
        return error(UNRECOGNIZED)
    detail = "Free tier" if free is True else "Pay as you go" if free is False else None
    return ok(balances=balances, detail=detail)
