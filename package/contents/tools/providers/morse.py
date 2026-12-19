# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's morse.ts (https://github.com/steipete/CodexBar, MIT).
"""Morse: the API key's spend limit, or the account's prepaid balance.

GET /v1/key describes the calling key. Money is in integer micro-dollars;
the *_credits fields are display copies and are not read. A key without a
spend limit returns the account balance (negative when the account owes); a
key with one returns only its own limit, spend, and remaining amount.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, dig, error, failure, money, ok, window

SPEC = {
    "id": "morse",
    "name": "Morse",
    "shortName": "M",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.trymorse.ai/keys",
    "defaultDetail": "Add a Morse API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or MORSE_API_KEY",
    "source": "GET https://inference.trymorse.ai/v1/key",
    "values": "Key spend limit (USD) or the account's prepaid balance",
    "icon": None,
}

KEY_URL = "https://inference.trymorse.ai/v1/key"
UNRECOGNIZED = "Morse returned an unrecognized key response"
RESETS = {"daily": "Day", "weekly": "Week", "monthly": "Month"}


class _Unrecognized(Exception):
    pass


def _dollars(value: Any, *, debt: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, int) or (value < 0 and not debt):
        raise _Unrecognized
    try:
        return value / 1_000_000
    except OverflowError:
        raise _Unrecognized from None


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("MORSE_API_KEY",))
    if not token:
        return None
    response = ctx.get(KEY_URL, bearer=token)
    if not response.ok:
        return failure(response, "Morse key request")
    key = response.data
    if not isinstance(key, dict):
        return error(UNRECOGNIZED)

    try:
        micros = dig(key, "account", "balance_micros")
        prepaid = None if micros is None else balance("balance", "Balance", _dollars(micros, debt=True), "USD")
        limit_window = None
        spend_limit = key.get("spend_limit")
        if spend_limit is not None:
            if not isinstance(spend_limit, dict):
                raise _Unrecognized
            limit = _dollars(spend_limit.get("limit_micros"))
            spent = _dollars(spend_limit.get("spent_micros"))
            remaining = _dollars(dig(key, "spend_remaining", "micros"))
            reset = spend_limit.get("reset")
            resets_at = spend_limit.get("resets_at") if reset != "never" and isinstance(spend_limit.get("resets_at"), str) else None
            label = RESETS.get(reset, "Key") if isinstance(reset, str) else "Key"
            limit_window = window("key", label, used=spent, remaining=remaining, limit=limit, reset_at=resets_at, currency="USD")
            if limit_window is None:
                return ok(detail=f"{money(remaining)} left of a {money(limit)} key limit")
        elif prepaid is None:
            raise _Unrecognized
    except _Unrecognized:
        return error(UNRECOGNIZED)
    return ok([limit_window], balances=[prepaid])
