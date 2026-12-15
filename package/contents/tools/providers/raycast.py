# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's raycast.ts (https://github.com/steipete/CodexBar, MIT).
"""Raycast: the monthly AI credit allowance of the signed-in account.

Read from the website's unofficial credits endpoint with the website session
(`__raycast_session`, plus `csrf_token` when present). The desktop app's
OAuth bearer does not work there, and website cookies must not be sent to
backend.raycast.com, so only those two cookies go to www.raycast.com.
"""

from __future__ import annotations

from typing import Any

from ._web import web_failure
from ._sdk import BROWSER_UA, Context, balance, cookie_pairs, error, iso, num, ok, window

SPEC = {
    "id": "raycast",
    "name": "Raycast",
    "shortName": "R",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://www.raycast.com/settings",
    "defaultDetail": "Paste a www.raycast.com Cookie header to read AI credits",
    "auth": "web",
    "setup": "cookie in providers.json (a Cookie header with __raycast_session from www.raycast.com), or browser cookies",
    "source": "GET https://www.raycast.com/frontend_api/current_user/ai_credits",
    "values": "Monthly AI credits left, with the renewal date",
    "icon": None,
}

URL = "https://www.raycast.com/frontend_api/current_user/ai_credits"
KEPT = ("__raycast_session", "csrf_token")
PLANS = {"pro": "Pro", "pro_plus": "Pro+", "max": "Max"}


def amount(value: Any) -> tuple[bool, float | None]:
    """(valid, value): absent is valid and None; anything non-numeric is not."""
    if value is None:
        return True, None
    if isinstance(value, bool):
        return False, None
    number = num(value, allow_negative=True)
    if number is None:
        return False, None
    return number >= 0, number


def fetch(ctx: Context) -> dict[str, Any] | None:
    header = ctx.cookie(["www.raycast.com", "raycast.com"], required=["__raycast_session"])
    if not header:
        return None
    pairs = cookie_pairs(header)
    if not pairs.get("__raycast_session"):
        return None
    cookie = "; ".join(f"{name}={pairs[name]}" for name in KEPT if name in pairs)

    response = ctx.get(URL, headers={
        "Cookie": cookie,
        "Origin": "https://www.raycast.com",
        "Referer": "https://www.raycast.com/settings",
        "User-Agent": BROWSER_UA,
    }, timeout=15)
    if response.status != 200 or response.error:
        return web_failure(response, "Raycast", expired=(401,))
    root = response.data
    if not isinstance(root, dict):
        return error("Invalid Raycast credits response")
    valid_remaining, remaining = amount(root.get("remaining_balance_credits"))
    valid_total, total = amount(root.get("total_balance_credits"))
    if not valid_remaining or not valid_total or (remaining is None and total is None):
        return error("Invalid Raycast credits response: credit amounts")
    renewal = root.get("next_credits_at")
    if renewal is not None and (not isinstance(renewal, str) or iso(renewal) is None):
        return error("Invalid Raycast credits response: next_credits_at")

    funding = root.get("funding_subscription")
    tier = funding.get("tier").strip() if isinstance(funding, dict) and isinstance(funding.get("tier"), str) else ""
    plan = PLANS.get(tier, tier) or None

    # Rollover can leave more credits than the grant; the grant stays the denominator.
    if remaining is not None and total is not None and total > 0:
        return ok([window("credits", "Credits", remaining=remaining, limit=total, reset_at=renewal)], detail=plan)
    return ok(balances=[balance("credits", "Credits", remaining, unit="credits")], detail=plan)
