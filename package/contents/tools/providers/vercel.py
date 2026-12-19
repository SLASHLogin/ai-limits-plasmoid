# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's vercel.js and vercel-budget.js (https://github.com/steipete/CodexBar, MIT).
"""Vercel AI Gateway: team credits, or a personal budget within a team.

An AI Gateway key reads the team's remaining credit balance and lifetime
spend from ai-gateway.vercel.sh. A Vercel access token plus team ID instead
reads the user's own AI Gateway budget from api.vercel.com; when a token is
configured it replaces the credit view, as in CodexBar. Each credential goes
only to its own origin.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ._sdk import Context, balance, dig, error, failure, money, num, ok, window

SPEC = {
    "id": "vercel",
    "name": "Vercel AI Gateway",
    "shortName": "V",
    "symbol": "vercel-symbolic.svg",
    "url": "https://vercel.com/dashboard/ai-gateway",
    "defaultDetail": "Add an AI Gateway API key to read team credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or AI_GATEWAY_API_KEY; for a personal budget, accessToken and teamId (VERCEL_ACCESS_TOKEN, VERCEL_TEAM_ID)",
    "source": "GET https://ai-gateway.vercel.sh/v1/credits, or api.vercel.com /v2/user and /ai-gateway/budgets/list",
    "values": "Team credit balance (USD), or personal budget (USD) with reset",
    "icon": {"from": "Lobe Icons vercel.svg", "license": "MIT", "mark": "Vercel logo", "owner": "Vercel Inc."},
}

TEAM = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
MONEY = re.compile(r"^-?\d+(?:\.\d+)?$")
LABELS = {"daily": "1d", "weekly": "7d", "monthly": "Month", "none": "Budget"}


def team_credits(ctx: Context, key: str) -> dict[str, Any]:
    response = ctx.get("https://ai-gateway.vercel.sh/v1/credits", bearer=key)
    if not response.ok:
        return failure(response, "Vercel AI Gateway credit request")
    amounts = [dig(response.data, name) for name in ("balance", "total_used")]
    if not all(isinstance(value, str) and MONEY.match(value) for value in amounts):
        return error("Vercel AI Gateway answered with an unrecognized credit balance")
    left, spent = float(amounts[0]), float(amounts[1])
    if not (math.isfinite(left) and math.isfinite(spent)):
        return error("Vercel AI Gateway answered with an unrecognized credit balance")
    return ok(balances=[balance("credits", "Credits", left, "USD")], detail=f"{money(spent)} spent in total")


def next_reset(period: str, now: datetime) -> str | None:
    """Vercel's documented UTC boundaries: midnight, Monday, the 1st."""
    now = now.astimezone(timezone.utc)
    today = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    if period == "daily":
        return (today + timedelta(days=1)).isoformat()
    if period == "weekly":
        return (today + timedelta(days=7 - today.weekday())).isoformat()
    if period == "monthly":
        year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
        return datetime(year, month, 1, tzinfo=timezone.utc).isoformat()
    return None


def personal_budget(ctx: Context, token: str, team: str) -> dict[str, Any]:
    response = ctx.get("https://api.vercel.com/v2/user", bearer=token)
    if not response.ok:
        return failure(response, "Vercel user request")
    user_id = dig(response.data, "user", "id")
    if not isinstance(user_id, str) or not user_id:
        return error("Vercel answered without a user")

    matches, cursors, cursor = [], set(), None
    for page in range(20):
        params = {"teamId": team, "scopeType": "user", "limit": 200}
        if cursor is not None:
            params["cursor"] = cursor
        response = ctx.get("https://api.vercel.com/ai-gateway/budgets/list", bearer=token, params=params)
        if not response.ok:
            return failure(response, "Vercel budget request")
        budgets = dig(response.data, "budgets")
        if not isinstance(budgets, list):
            return error("Vercel returned an unrecognized budget list")
        for budget in budgets:
            if dig(budget, "scopeType") != "user" or dig(budget, "scopeId") not in (user_id, f"usr_{user_id}"):
                continue
            if budget.get("active") is True and budget.get("archived") is False:
                matches.append(budget)
        cursor = dig(response.data, "nextCursor")
        if cursor is None:
            break
        if not isinstance(cursor, str) or not cursor or cursor in cursors or page == 19:
            return error("Vercel budget list did not finish paging")
        cursors.add(cursor)

    # A custom budget takes precedence over an inherited default.
    custom = [budget for budget in matches if budget.get("source") != "default"]
    effective = custom or matches
    if len(effective) > 1:
        return error("Vercel returned more than one personal budget")
    if not effective:
        return ok(detail="No personal budget configured")
    budget = effective[0]
    limit, spent, period = num(budget.get("limitAmount")), num(budget.get("currentSpend")), budget.get("refreshPeriod")
    if not limit or spent is None or period not in LABELS:
        return error("Vercel returned an unrecognized personal budget")
    return ok([window("budget", LABELS[period], used=spent, limit=limit, reset_at=next_reset(period, ctx.now()), currency="USD")])


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("accessToken", env=("VERCEL_ACCESS_TOKEN",))
    if token:
        team = ctx.setting("teamId", ("VERCEL_TEAM_ID",))
        if not team:
            return error("Set teamId in providers.json to read your personal budget")
        if not TEAM.match(str(team)):
            return error("Invalid Vercel teamId; use the team ID or slug without spaces")
        return personal_budget(ctx, token, str(team))
    key = ctx.secret("apiKey", env=("AI_GATEWAY_API_KEY",))
    return team_credits(ctx, key) if key else None
