# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's poe.js (https://github.com/steipete/CodexBar, MIT).
"""Poe: the API key's point balance.

GET /usage/current_balance with the key as a bearer token. CodexBar also
pages through /usage/points_history for recent spend; that history is left
for the later spend-history work.
"""

from __future__ import annotations

from typing import Any

from ._b2 import amount
from ._sdk import Context, balance, error, failure, ok, unauthenticated

SPEC = {
    "id": "poe",
    "name": "Poe",
    "shortName": "P",
    "symbol": "poe-symbolic.svg",
    "url": "https://poe.com/api/keys",
    "defaultDetail": "Add a Poe API key to read the point balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or POE_API_KEY",
    "source": "GET https://api.poe.com/usage/current_balance",
    "values": "Point balance",
    "icon": {"from": "Lobe Icons poe.svg", "license": "MIT", "mark": "Poe logo", "owner": "Quora, Inc."},
}

URL = "https://api.poe.com/usage/current_balance"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("POE_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if response.status in (401, 403):
        return unauthenticated("Poe rejected the API key; update it in providers.json")
    if not response.ok:
        return failure(response, "Poe balance request")
    payload = response.data
    if not isinstance(payload, dict):
        return error("Poe answered with an unrecognised balance")
    raw = payload.get("current_point_balance")
    points = amount(raw) if isinstance(raw, (int, float, str)) else None
    if raw is not None and points is None:
        return error("Poe answered with an unrecognised balance")
    return ok(balances=[balance("points", "Points", points, unit="points")])
