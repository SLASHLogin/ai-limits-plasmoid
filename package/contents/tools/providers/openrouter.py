# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's openrouter.js (https://github.com/steipete/CodexBar, MIT).
"""OpenRouter: the API key's spending cap and the account's credit balance.

Both answer an ordinary API key through OpenRouter's documented API:
/api/v1/key for the key's own limit and spend counters, /api/v1/credits for
the credits bought and used across the account.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ._opencode import stored_key
from ._sdk import Context, balance, dig, endpoint_setting, error, failure, money, num, ok, window

SPEC = {
    "id": "openrouter",
    "name": "OpenRouter",
    "shortName": "O",
    "symbol": "openrouter-symbolic.svg",
    "url": "https://openrouter.ai/settings/credits",
    "defaultDetail": "Add an OpenRouter API key to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or OPENROUTER_API_KEY, or the key OpenCode stores",
    "source": "GET https://openrouter.ai/api/v1/key and /api/v1/credits",
    "values": "Key spending cap (USD) and account credit balance",
    "icon": {"from": "Lobe Icons openrouter.svg", "license": "MIT", "mark": "OpenRouter logo", "owner": "OpenRouter, Inc."},
}

DEFAULT_BASE = "https://openrouter.ai/api/v1"
# The key's limit_reset names the counter its cap is measured against.
RESET_COUNTERS = {"daily": ("usage_daily", "Day"), "weekly": ("usage_weekly", "Week"), "monthly": ("usage_monthly", "Month")}


def next_reset(period: str, now: datetime) -> tuple[datetime | None, int | None]:
    """When a capped key's counter resets, and the window's length in minutes.

    OpenRouter resets daily and monthly caps at midnight UTC. A weekly cap's
    boundary is not documented, so it gets no reset rather than a guess.
    """
    midnight = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "daily":
        return midnight + timedelta(days=1), 1440
    if period == "monthly":
        first = midnight.replace(day=1)
        return (first.replace(year=first.year + 1, month=1) if first.month == 12
                else first.replace(month=first.month + 1)), None
    return None, None


def key_window(key: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    limit = num(key.get("limit"))
    if limit is None or limit <= 0:
        return None
    period = key.get("limit_reset").strip().lower() if isinstance(key.get("limit_reset"), str) else ""
    counter, label = RESET_COUNTERS.get(period, ("usage", "Key"))
    reset, minutes = next_reset(period, now)
    remaining = num(key.get("limit_remaining"), allow_negative=True)
    if remaining is not None:
        return window("key", label, remaining=min(limit, max(0, remaining)), limit=limit, currency="USD",
                      reset_at=reset, minutes=minutes)
    used = num(key.get(counter))
    if used is None:
        used = num(key.get("usage"))
    return window("key", label, used=used, limit=limit, currency="USD", reset_at=reset, minutes=minutes)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("OPENROUTER_API_KEY",)) or stored_key(ctx, "openrouter")
    if not token:
        return None
    base = endpoint_setting(ctx, "apiUrl", ("OPENROUTER_API_URL",), DEFAULT_BASE, bare_host=True)
    if base is None:
        # Fail closed: never send the key to openrouter.ai when the user
        # pointed it somewhere else, even somewhere this refuses.
        return error("OPENROUTER_API_URL must be an HTTPS URL")
    base = base.rstrip("/")
    headers = {"X-Title": "AI Limits"}

    key_response = ctx.get(f"{base}/key", bearer=token, headers=headers)
    if not key_response.ok:
        return failure(key_response, "OpenRouter key request")
    key = dig(key_response.data, "data")
    if not isinstance(key, dict):
        return error("OpenRouter answered the key request without key data")

    credits = None
    credits_response = ctx.get(f"{base}/credits", bearer=token, headers=headers)
    if credits_response.ok:
        data = dig(credits_response.data, "data")
        total = num(dig(data, "total_credits"))
        used = num(dig(data, "total_usage"))
        if total is not None and used is not None:
            credits = balance("credits", "Credits", max(0.0, total - used), "USD")

    detail = None
    monthly = num(key.get("usage_monthly"))
    if monthly is not None:
        detail = f"{money(monthly)} this month"
    return ok([key_window(key, ctx.now())], balances=[credits], detail=detail)
