# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's moonshot.js (https://github.com/steipete/CodexBar, MIT).
"""Moonshot / Kimi Open Platform: the API account's prepaid balance.

GET /v1/users/me/balance answers an ordinary API key with available, voucher,
and cash balances. Keys are regional: International (api.moonshot.ai) bills
in USD, China mainland (api.moonshot.cn) in CNY, and a key only works on the
host that issued it, so the region is a setting rather than a guess.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, dig, error, failure, num, ok

SPEC = {
    "id": "moonshot",
    "name": "Moonshot",
    "shortName": "M",
    "symbol": "moonshot-symbolic.svg",
    "url": "https://platform.moonshot.ai/console/account",
    "defaultDetail": "Add a Moonshot API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or MOONSHOT_API_KEY / MOONSHOT_KEY; "
             "region \"international\" (default) or \"china\", or MOONSHOT_REGION",
    "source": "GET https://api.moonshot.ai/v1/users/me/balance (api.moonshot.cn for China)",
    "values": "Available balance (USD, or CNY in China); cash deficit when negative",
    "icon": {"from": "Lobe Icons moonshot.svg", "license": "MIT", "mark": "Moonshot AI logo", "owner": "Moonshot AI"},
}

REGIONS = {
    "international": ("https://api.moonshot.ai", "USD", "https://platform.moonshot.ai/console/account"),
    "china": ("https://api.moonshot.cn", "CNY", "https://platform.kimi.com/console/account"),
}
ALIASES = {"global": "international", "intl": "international", "cn": "china", "mainland": "china"}


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", ("MOONSHOT_REGION",), "international")).strip().strip("'\"").lower()
    raw = ALIASES.get(raw, raw)
    return raw if raw in REGIONS else "international"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("MOONSHOT_API_KEY", "MOONSHOT_KEY"))
    if not token:
        return None
    origin, currency, console = REGIONS[region(ctx)]

    response = ctx.get(f"{origin}/v1/users/me/balance", bearer=token)
    if not response.ok:
        return failure(response, "Moonshot balance request")
    root = response.data
    data = dig(root, "data")
    if not isinstance(root, dict) or not isinstance(data, dict):
        return error("Moonshot answered without balance data")
    if root.get("code") not in (0, None) or root.get("status") is False:
        return error(f"Moonshot API error: code {root.get('code')}")

    available = num(data.get("available_balance"), allow_negative=True)
    cash = num(data.get("cash_balance"), allow_negative=True)
    detail = None
    if cash is not None and cash < 0:
        symbol = "$" if currency == "USD" else "¥"
        detail = f"{symbol}{abs(cash):.2f} in deficit"
    return ok(balances=[balance("balance", "Balance", available, currency)], detail=detail, source_url=console)
