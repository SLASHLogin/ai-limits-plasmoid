# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's tinyapi.js (https://github.com/steipete/CodexBar, MIT).
"""TinyApi: the account's available credits.

Read from the web console's GET /api/user/credits with the signed-in session
(`__Secure-authjs.session-token`, or its numbered chunks). The figure is an
aggregate of free and purchased credits; no allowance or renewal is inferred.
TinyApi's tool API keys cannot read it.
"""

from __future__ import annotations

from typing import Any

from ._web import web_failure
from ._sdk import Context, balance, error, num, ok

SPEC = {
    "id": "tinyapi",
    "name": "TinyApi",
    "shortName": "T",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://tinyapi.rest/dashboard",
    "defaultDetail": "Paste a tinyapi.rest Cookie header to read credits",
    "auth": "web",
    "setup": "cookie in providers.json (a tinyapi.rest Cookie header with __Secure-authjs.session-token), or browser cookies",
    "source": "GET https://tinyapi.rest/api/user/credits",
    "values": "Available credits",
    "icon": None,
}

SESSION = "__Secure-authjs.session-token"


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["tinyapi.rest"], required=[SESSION, f"{SESSION}.0"])
    if not cookie:
        return None
    response = ctx.get("https://tinyapi.rest/api/user/credits", headers={"Cookie": cookie}, timeout=15)
    if response.status != 200 or response.error:
        return web_failure(response, "TinyApi")
    payload = response.data
    available = payload.get("data", {}).get("totalAvailable") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else None
    if not isinstance(payload, dict) or payload.get("success") is not True or isinstance(available, bool) \
            or not isinstance(available, (int, float)) or num(available) is None:
        return error("TinyApi credits response is missing a valid available balance")
    return ok(balances=[balance("credits", "Credits", available, unit="credits")])
