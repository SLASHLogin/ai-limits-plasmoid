# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's parallel.ts (https://github.com/steipete/CodexBar, MIT).
"""Parallel: the prepaid credit balance of the platform account.

Read with the platform.parallel.ai session from the dashboard's own internal
RPC (POST /api/rpc/billing/payments/refresh-balance, amounts in US cents).
It is undocumented, so any unexpected shape is an error, never a zero.
Parallel API keys cannot read the balance.
"""

from __future__ import annotations

from typing import Any

from ._web import is_html, session_expired, web_failure
from ._sdk import Context, balance, error, money, ok

SPEC = {
    "id": "parallel",
    "name": "Parallel",
    "shortName": "P",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://platform.parallel.ai",
    "defaultDetail": "Paste a platform.parallel.ai Cookie header to read the balance",
    "auth": "web",
    "setup": "cookie in providers.json (a Cookie header from a signed-in platform.parallel.ai request), or browser cookies",
    "source": "POST https://platform.parallel.ai/api/rpc/billing/payments/refresh-balance",
    "values": "Prepaid credit balance (USD) and pending debit",
    "icon": None,
}

ORIGIN = "https://platform.parallel.ai"


def finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        numeric = float(value)
    except OverflowError:
        return False
    return numeric == numeric and abs(numeric) != float("inf")


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["platform.parallel.ai"])
    if not cookie:
        return None
    response = ctx.post(f"{ORIGIN}/api/rpc/billing/payments/refresh-balance", json_body={},
                        headers={"Cookie": cookie, "Origin": ORIGIN})
    if response.status == 200 and is_html(response) or 300 <= response.status < 400:
        return session_expired("Parallel")
    if response.status != 200 or response.error:
        return web_failure(response, "Parallel")
    payload = response.data
    data = payload.get("data") if isinstance(payload, dict) and payload.get("kind") == "ok" else None
    if not isinstance(data, dict) or not finite(data.get("balance")):
        return error("Parallel billing response format changed")
    pending = data.get("pendingDebitBalanceCents")
    detail = f"{money(pending / 100)} pending debit" if finite(pending) and pending != 0 else None
    return ok(balances=[balance("balance", "Balance", data["balance"] / 100, "USD")], detail=detail)
