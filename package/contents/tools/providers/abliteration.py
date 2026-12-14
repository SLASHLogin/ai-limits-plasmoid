# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's abliteration.js (https://github.com/steipete/CodexBar, MIT).
"""abliteration.ai: prepaid USD credits left.

GET /v1/credits with the key as a bearer token, a non-billable request.
The balance is total credits minus cumulative usage, floored at zero as
for OpenRouter; the spend itself goes in the detail line.
"""

from __future__ import annotations

from typing import Any

from ._b2 import money
from ._sdk import Context, balance, dig, error, failure, num, ok, unauthenticated

SPEC = {
    "id": "abliteration",
    "name": "abliteration.ai",
    "shortName": "A",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://abliteration.ai",
    "defaultDetail": "Add an abliteration.ai API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or ABLITERATION_API_KEY",
    "source": "GET https://api.abliteration.ai/v1/credits",
    "values": "Prepaid credit balance (USD) and credits used",
    "icon": None,
}

URL = "https://api.abliteration.ai/v1/credits"


def dollars(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return num(value)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("ABLITERATION_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if response.status in (401, 403):
        return unauthenticated("abliteration.ai rejected the API key; update it in providers.json")
    if not response.ok:
        return failure(response, "abliteration.ai credits request")
    data = dig(response.data, "data")
    total = dollars(dig(data, "total_credits"))
    used = dollars(dig(data, "total_usage"))
    if not isinstance(data, dict) or total is None or used is None:
        return error("abliteration.ai answered with unrecognised credits")
    left = round(max(0.0, total - used), 6)
    return ok(balances=[balance("credits", "Credits", left, "USD")], detail=f"{money(used)} of {money(total)} used")
