# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's fal.js (https://github.com/steipete/CodexBar, MIT).
"""fal: the account's credit balance.

GET /v1/account/billing?expand=credits with "Authorization: Key <key>". The
key needs the billing:usage:read permission (the BILLING, READONLY, or FULL
preset); an inference-only key gets a 403. fal sometimes answers 200
without the credits block, which is reported as unavailable, never zero.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._sdk import Context, balance, error, failure, forbidden, ok

SPEC = {
    "id": "fal",
    "name": "fal",
    "shortName": "F",
    "symbol": "fal-symbolic.svg",
    "url": "https://fal.ai/dashboard/billing",
    "defaultDetail": "Add a fal API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or FAL_KEY (needs billing:usage:read)",
    "source": "GET https://api.fal.ai/v1/account/billing?expand=credits",
    "values": "Credit balance",
    "icon": {"from": "Lobe Icons fal.svg", "license": "MIT", "mark": "fal logo", "owner": "Features & Labels, Inc."},
}

URL = "https://api.fal.ai/v1/account/billing"
DECIMAL = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*$")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("FAL_KEY",))
    if not token:
        return None
    response = ctx.get(URL, params={"expand": "credits"}, headers={"Authorization": f"Key {token}"})
    if response.status == 403:
        return forbidden("fal key lacks the billing:usage:read permission")
    if not response.ok:
        return failure(response, "fal billing request")
    data = response.data
    if not isinstance(data, dict):
        return error("fal answered with an unrecognised billing response")
    credits = data.get("credits")
    if not isinstance(credits, dict):
        return error("fal did not return the credit balance this time")
    raw = credits.get("current_balance")
    if isinstance(raw, str) and DECIMAL.match(raw):
        raw = float(raw)
    try:
        finite = not isinstance(raw, bool) and isinstance(raw, (int, float)) and math.isfinite(float(raw))
    except OverflowError:
        finite = False
    if not finite:
        return error("fal answered with an unrecognised credit balance")
    currency = credits.get("currency")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        currency = "USD"
    return ok(balances=[balance("credits", "Credits", raw, currency)])
