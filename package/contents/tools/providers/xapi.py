# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's xapi.js (https://github.com/steipete/CodexBar, MIT).
"""X API: the prepaid wallet for X (Twitter) API calls, from the developer console.

console.x.com/api/me names the signed-in account; /api/accounts/{id}/credits
gives purchased and free credit balances, both already in dollars. The
session needs auth_token and ct0; ct0 doubles as the X-CSRF-Token header.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._web import cookie_header
from ._sdk import (
    Context,
    balance,
    cookie_pairs,
    dig,
    error,
    failure,
    forbidden,
    money,
    num,
    ok,
    rate_limited,
    unauthenticated,
)

SPEC = {
    "id": "xapi",
    "name": "X API",
    "shortName": "X",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.x.com",
    "defaultDetail": "Sign in to console.x.com to read the API balance",
    "auth": "web",
    "setup": "cookie in providers.json (console.x.com Cookie header with auth_token and ct0), or browser cookies",
    "source": "GET https://console.x.com/api/me and /api/accounts/{id}/credits",
    "values": "Prepaid API credit balance (USD)",
    "icon": None,
}

CONSOLE = "https://console.x.com"
EXPIRED = "X API session expired; sign in to console.x.com again"


class Expired(Exception):
    pass


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


def request(ctx: Context, path: str, headers: dict[str, str]) -> Any:
    response = ctx.get(f"{CONSOLE}{path}", headers=headers)
    if response.status == 401:
        raise Expired()
    if response.status == 403:
        raise Failed(forbidden("X developer console access was denied"))
    if response.status == 429:
        raise Failed(rate_limited("X API console is rate limited; wait before refreshing"))
    data = response.data
    # The console also reports an expired session as HTTP 400 with error code 215.
    errors = data.get("errors") if isinstance(data, dict) else None
    if response.status == 400 and isinstance(errors, list) and any(
            isinstance(item, dict) and item.get("code") == 215 for item in errors):
        raise Expired()
    if not response.ok:
        raise Failed(failure(response, "X developer console request"))
    return data


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = cookie_header(ctx, ["console.x.com", "x.com"], ["auth_token", "ct0"])
    if not cookie:
        return None
    pairs = cookie_pairs(cookie)
    if not pairs.get("auth_token") or not pairs.get("ct0"):
        return unauthenticated("The X console cookie needs both auth_token and ct0")
    headers = {"Cookie": cookie, "Accept": "application/json", "X-CSRF-Token": pairs["ct0"]}
    try:
        me = request(ctx, "/api/me", headers)
        account = dig(me, "account", "id")
        if isinstance(account, int) and not isinstance(account, bool) and account >= 0:
            account = str(account)
        if not isinstance(account, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", account):
            return error("X API returned an unrecognized account")
        credits = request(ctx, f"/api/accounts/{account}/credits", headers)
    except Expired:
        return unauthenticated(EXPIRED)
    except Failed as problem:
        return problem.record
    paid = num(dig(credits, "credits", "balance"), allow_negative=True)
    free_block = credits.get("freeCredits") if isinstance(credits, dict) else None
    free = 0 if free_block is None else num(dig(free_block, "balance"), allow_negative=True)
    if paid is None or free is None or not math.isfinite(paid + free):
        return error("X API returned an unrecognized dollar balance")
    detail = f"{money(free)} free" if free else None
    return ok(balances=[balance("credits", "Balance", paid + free, "USD")], detail=detail)
