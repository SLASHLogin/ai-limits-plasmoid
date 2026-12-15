# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's DeepSeekUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""DeepSeek: the prepaid credit balance.

An API key reads the documented /user/balance endpoint. Without one, a
DeepSeek Platform session token (the `userToken` the dashboard keeps in local
storage, pasted by hand) reads the same balance from the dashboard's user
summary. The key wins when both are set, as in CodexBar.
"""

from __future__ import annotations

from typing import Any

from ._opencode import stored_key
from ._sdk import Context, balance, dig, error, failure, money, num, ok, unauthenticated

SPEC = {
    "id": "deepseek",
    "name": "DeepSeek",
    "shortName": "D",
    "symbol": "deepseek-symbolic.svg",
    "url": "https://platform.deepseek.com/usage",
    "defaultDetail": "Add a DeepSeek API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or DEEPSEEK_API_KEY / DEEPSEEK_KEY, or the key OpenCode stores; "
    "without a key, platformToken (the platform.deepseek.com userToken), "
    "or DEEPSEEK_PLATFORM_TOKEN / DEEPSEEK_USER_TOKEN",
    "source": "GET https://api.deepseek.com/user/balance, "
    "or https://platform.deepseek.com/api/v0/users/get_user_summary",
    "values": "Prepaid credit balance (USD or CNY)",
    "icon": {"from": "Lobe Icons deepseek.svg", "license": "MIT", "mark": "DeepSeek logo", "owner": "DeepSeek"},
}

BALANCE_URL = "https://api.deepseek.com/user/balance"
SUMMARY_URL = "https://platform.deepseek.com/api/v0/users/get_user_summary"
# Platform codes that mean the session token has expired or was revoked.
EXPIRED_CODES = {40002, 40003}


class ParseError(Exception):
    pass


def pick(balances: list[dict[str, Any]]) -> dict[str, Any] | None:
    """USD when funded, else any funded currency, else USD, else the first:
    an empty USD row must not hide a positive CNY balance."""
    for test in (
        lambda b: b["currency"] == "USD" and b["total"] > 0,
        lambda b: b["total"] > 0,
        lambda b: b["currency"] == "USD",
        lambda b: True,
    ):
        for candidate in balances:
            if test(candidate):
                return candidate
    return None


def parse_api(payload: Any) -> tuple[list[dict[str, Any]], bool | None]:
    infos = dig(payload, "balance_infos")
    if not isinstance(infos, list):
        raise ParseError
    balances = []
    for info in infos:
        values = [num(dig(info, field), allow_negative=True) for field in ("total_balance", "granted_balance", "topped_up_balance")]
        currency = dig(info, "currency")
        if any(value is None for value in values) or not isinstance(currency, str):
            raise ParseError
        balances.append({"currency": currency.upper(), "total": values[0], "granted": values[1], "paid": values[2]})
    available = dig(payload, "is_available")
    return balances, available if isinstance(available, bool) else None


def parse_platform(payload: Any) -> list[dict[str, Any]] | dict[str, Any]:
    """The wallets summed per currency, or a record for a refused session."""
    for code in (dig(payload, "code"), dig(payload, "data", "biz_code")):
        if isinstance(code, int) and code != 0:
            if code in EXPIRED_CODES:
                return unauthenticated("DeepSeek Platform session expired; paste a fresh platformToken")
            return error(f"DeepSeek Platform answered with code {code}")
    summary = dig(payload, "data", "biz_data")
    if not isinstance(summary, dict):
        raise ParseError
    totals: dict[str, dict[str, float]] = {}
    for field, kind in (("normal_wallets", "paid"), ("bonus_wallets", "granted")):
        wallets = summary.get(field)
        if not isinstance(wallets, list):
            raise ParseError
        for wallet in wallets:
            value = num(dig(wallet, "balance"), allow_negative=True)
            currency = dig(wallet, "currency")
            if value is None or not isinstance(currency, str):
                raise ParseError
            entry = totals.setdefault(currency.upper(), {"paid": 0.0, "granted": 0.0})
            entry[kind] += value
    return [
        {"currency": currency, "total": entry["paid"] + entry["granted"], "granted": entry["granted"], "paid": entry["paid"]}
        for currency, entry in sorted(totals.items())
    ]


def record(balances: list[dict[str, Any]], available: bool | None) -> dict[str, Any]:
    selected = pick(balances)
    if selected is None:
        return ok([], detail="DeepSeek reported no balance")
    currency = selected["currency"]
    if available is None:
        available = selected["total"] > 0
    if selected["total"] <= 0:
        detail = "Add credits at platform.deepseek.com"
    elif not available:
        detail = "Balance unavailable for API calls"
    else:
        detail = f"Paid {money(selected['paid'], currency)} · Granted {money(selected['granted'], currency)}"
    return ok(balances=[balance("balance", "Balance", selected["total"], currency)], detail=detail)


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("DEEPSEEK_API_KEY", "DEEPSEEK_KEY")) or stored_key(ctx, "deepseek")
    token = None if key else ctx.secret("platformToken", env=("DEEPSEEK_PLATFORM_TOKEN", "DEEPSEEK_USER_TOKEN"))
    if not key and not token:
        return None
    try:
        if key:
            response = ctx.get(BALANCE_URL, bearer=key)
            if not response.ok:
                return failure(response, "DeepSeek balance request")
            return record(*parse_api(response.data))
        response = ctx.get(SUMMARY_URL, bearer=token)
        if response.status in (401, 403):
            return unauthenticated("DeepSeek Platform session expired; paste a fresh platformToken")
        if not response.ok:
            return failure(response, "DeepSeek Platform request")
        parsed = parse_platform(response.data)
        if isinstance(parsed, dict):
            return parsed
        return record(parsed, None)
    except ParseError:
        return error("DeepSeek answered with an unrecognised balance")
