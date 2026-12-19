# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's zenmux.js (https://github.com/steipete/CodexBar, MIT).
"""ZenMux: rolling 5-hour and 7-day subscription quotas, and the PAYG balance.

Both come from ZenMux's documented Management API and need a Management API
key; ordinary inference keys are refused there.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, dig, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "zenmux",
    "name": "ZenMux",
    "shortName": "Z",
    "symbol": "zenmux-symbolic.svg",
    "url": "https://zenmux.ai/platform/management",
    "defaultDetail": "Add a ZenMux Management API key to read quotas",
    "auth": "api",
    "setup": "apiKey (Management API key) in providers.json, or ZENMUX_MANAGEMENT_API_KEY",
    "source": "GET https://zenmux.ai/api/v1/management/subscription/detail and /payg/balance",
    "values": "Rolling 5h and 7d quotas (%) with reset; PAYG balance (USD)",
    "icon": {"from": "Lobe Icons zenmux.svg", "license": "MIT", "mark": "ZenMux logo", "owner": "ZenMux"},
}

BASE = "https://zenmux.ai/api/v1/management"
REJECTED = "ZenMux rejected the key; use a Management API key, not an inference key"


def quota_window(id: str, label: str, quota: Any) -> dict[str, Any] | None:
    share = num(dig(quota, "usage_percentage"))
    if share is None:
        return None
    return window(id, label, used_percent=share * 100, reset_at=dig(quota, "resets_at"))


def title(text: str) -> str:
    return " ".join(word[:1].upper() + word[1:].lower() for word in text.split())


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("ZENMUX_MANAGEMENT_API_KEY",))
    if not token:
        return None
    response = ctx.get(f"{BASE}/subscription/detail", bearer=token, timeout=15)
    if response.status in (401, 403):
        return unauthenticated(REJECTED)
    if not response.ok:
        return failure(response, "ZenMux subscription request")
    data = dig(response.data, "data")
    if dig(response.data, "success") is not True or not isinstance(data, dict):
        return error("ZenMux answered with an unexpected subscription format")

    windows = [quota_window("5h", "5h", data.get("quota_5_hour")), quota_window("7d", "7d", data.get("quota_7_day"))]

    payg = None
    balance_response = ctx.get(f"{BASE}/payg/balance", bearer=token, timeout=15)
    if balance_response.status in (401, 403):
        return unauthenticated(REJECTED)
    credits = dig(balance_response.data, "data") if balance_response.ok else None
    if dig(balance_response.data, "success") is True and str(dig(credits, "currency") or "").strip().lower() == "usd":
        payg = balance("payg", "PAYG", dig(credits, "total_credits"), "USD")

    parts = []
    tier = dig(data, "plan", "tier")
    if isinstance(tier, str) and tier.strip():
        parts.append(f"{title(tier.strip())} plan")
    status = data.get("account_status")
    if isinstance(status, str) and status.strip() and status.strip().lower() != "healthy":
        parts.append(title(status.strip().replace("_", " ")))
    return ok(windows, balances=[payg], detail=" · ".join(parts) or None)
