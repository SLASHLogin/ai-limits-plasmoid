# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's xkiro.ts (https://github.com/steipete/CodexBar, MIT).
"""xKiro: the account's daily free-token allowance.

/v1/usage is documented as free to call (it consumes no tokens or rate-limit
capacity) and reports account-wide counters. The free-token counter resets
at 00:00 UTC. The wallet balance in the same response is shown beside it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ._sdk import Context, balance, dig, error, failure, ok, window

SPEC = {
    "id": "xkiro",
    "name": "xKiro",
    "shortName": "X",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://docs.xkiro.com/api/usage/",
    "defaultDetail": "Add an xKiro API key to read the free-token allowance",
    "auth": "api",
    "setup": "apiKey in providers.json, or XKIRO_API_KEY",
    "source": "GET https://api.xkiro.com/v1/usage",
    "values": "Daily free-token allowance with 00:00 UTC reset; wallet balance (USD)",
    "icon": None,
}


def counter(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("XKIRO_API_KEY",))
    if not token:
        return None
    response = ctx.get("https://api.xkiro.com/v1/usage", bearer=token)
    if not response.ok:
        return failure(response, "xKiro usage request")
    root = response.data
    free = dig(root, "free_tokens")
    if dig(root, "object") != "usage" or not isinstance(free, dict):
        return error("xKiro answered with an unrecognized usage format")
    used, limit, remaining = (counter(free.get(name)) for name in ("used_today", "limit_per_day", "remaining"))
    for name in ("used_today", "limit_per_day", "remaining"):
        if free.get(name) is not None and counter(free.get(name)) is None:
            return error("xKiro answered with malformed counters")

    now = ctx.now().astimezone(timezone.utc)
    midnight = datetime(now.year, now.month, now.day, tzinfo=timezone.utc) + timedelta(days=1)
    daily = window("free", "1d", used=used, remaining=remaining, limit=limit, reset_at=midnight.isoformat(), unit="count")
    wallet = balance("wallet", "Wallet", dig(root, "wallet", "balance_usd"), "USD")

    plan = root.get("plan")
    parts = ["Pay as you go" if plan is None else str(plan).strip()]
    if free.get("limit_per_day", "absent") is None:
        parts.append("no daily cap reported")
    return ok([daily], balances=[wallet], detail=" · ".join(part for part in parts if part) or None)
