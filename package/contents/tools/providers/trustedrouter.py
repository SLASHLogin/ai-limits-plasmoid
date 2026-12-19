# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's trustedrouter.ts (https://github.com/steipete/CodexBar, MIT).
"""TrustedRouter: an API key's spending limit and spend.

/v1/key follows OpenRouter's /key shape and adds integer microdollar copies
of every money field, which are the ones read here. limit_remaining already
excludes spend held for in-flight requests, so it is used as is.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, dig, error, failure, money, ok, window

SPEC = {
    "id": "trustedrouter",
    "name": "TrustedRouter",
    "shortName": "T",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://trustedrouter.com/console/api-keys",
    "defaultDetail": "Add a TrustedRouter API key to read its limit",
    "auth": "api",
    "setup": "apiKey in providers.json, or TRUSTEDROUTER_API_KEY",
    "source": "GET https://api.trustedrouter.com/v1/key",
    "values": "Key spending limit (USD); monthly spend",
    "icon": None,
}

MISSING = object()


def dollars(data: dict[str, Any], key: str) -> Any:
    """USD from an integer microdollar field; None for an explicit null, MISSING when malformed."""
    value = data.get(key, MISSING)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return MISSING
    return value / 1_000_000


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("TRUSTEDROUTER_API_KEY",))
    if not token:
        return None
    response = ctx.get("https://api.trustedrouter.com/v1/key", bearer=token)
    if not response.ok:
        return failure(response, "TrustedRouter key request")
    data = dig(response.data, "data")
    if not isinstance(data, dict):
        return error("TrustedRouter answered without key data")
    monthly = dollars(data, "usage_monthly_microdollars")
    limit = dollars(data, "limit_microdollars")
    remaining = dollars(data, "limit_remaining_microdollars")
    if MISSING in (monthly, limit, remaining) or monthly is None or (limit is None) != (remaining is None):
        return error("TrustedRouter answered with malformed amounts")

    key = window("key", "Limit", remaining=min(remaining, limit), limit=limit, currency="USD") if limit else None
    return ok([key], detail=f"{money(monthly)} this month")
