# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's manus.js (https://github.com/steipete/CodexBar, MIT).
"""Manus: monthly and refreshing credits, read with the web session.

The session_id cookie value is sent as a bearer token to the Connect RPC
GetAvailableCredits; the answer may come bare or wrapped in data / result /
response / availableCredits.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import credentials
from ._sdk import Context, balance, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "manus",
    "name": "Manus",
    "shortName": "M",
    "symbol": "manus-symbolic.svg",
    "url": "https://manus.im/app",
    "defaultDetail": "Sign in to manus.im to read credits",
    "auth": "web",
    "setup": "cookie (Cookie header with session_id, or its value) or sessionToken in providers.json, "
             "MANUS_SESSION_TOKEN or MANUS_COOKIE, or browser cookies",
    "source": "POST https://api.manus.im/user.v1.UserService/GetAvailableCredits",
    "values": "Refresh credits, monthly credits and the credit balance",
    "icon": {"from": "Lobe Icons manus.svg", "license": "MIT", "mark": "Manus logo", "owner": "Butterfly Effect Pte. Ltd."},
}

URL = "https://api.manus.im/user.v1.UserService/GetAvailableCredits"
CREDIT_KEYS = (
    "totalCredits", "freeCredits", "periodicCredits", "addonCredits",
    "refreshCredits", "maxRefreshCredits", "proMonthlyCredits", "eventCredits",
)
# Legacy numeric reset dates count from Foundation's 2001 reference epoch.
APPLE_EPOCH_OFFSET = 978307200
INTERVALS = {"daily": "Day", "day": "Day", "weekly": "Week", "week": "Week", "monthly": "Month", "month": "Month"}


def session_token(raw: str) -> str | None:
    match = re.search(r"(?:^|;)\s*session_id\s*=\s*([^;]+)", raw, re.IGNORECASE)
    if match:
        return match.group(1).strip() or None
    return raw.strip() if raw.strip() and not re.search(r"[=;]", raw) else None


def credits_object(root: Any) -> dict[str, Any] | None:
    if not isinstance(root, dict):
        return None
    for key in ("data", "result", "response", "availableCredits"):
        if root.get(key) is not None:
            root = root[key]
            break
    if isinstance(root, dict) and any(key in root for key in CREDIT_KEYS):
        return root
    return None


def fetch(ctx: Context) -> dict[str, Any] | None:
    candidates = credentials(
        ctx, ["manus.im"], ["session_id"],
        env=("MANUS_COOKIE",),
        token_env=("MANUS_SESSION_TOKEN", "MANUS_SESSION_ID"),
    )
    tokens = [token for token in (session_token(raw) for raw in candidates) if token]
    if not tokens:
        return None
    rejected = False
    root = None
    for token in dict.fromkeys(tokens):
        response = ctx.post(URL, json_body={}, bearer=token, headers={
            "Origin": "https://manus.im",
            "Referer": "https://manus.im/",
            "Connect-Protocol-Version": "1",
        })
        if response.status in (401, 403):
            rejected = True
            continue
        if not response.ok:
            return failure(response, "Manus credits request")
        root = response.data
        break
    if root is None:
        return unauthenticated("Manus session expired; sign in again" if rejected else "No Manus session token")

    data = credits_object(root)
    if data is None:
        return error("Manus response is missing its credit fields")

    def value(key: str) -> float | None:
        return num(data.get(key), allow_negative=True)

    reset = data.get("nextRefreshTime")
    reset_num = num(reset)
    if reset_num is not None:
        reset = reset_num + APPLE_EPOCH_OFFSET if reset_num > 0 else None
    elif not (isinstance(reset, str) and re.match(r"^\d{4}-\d{2}-\d{2}T", reset)):
        reset = None

    monthly, periodic = value("proMonthlyCredits"), value("periodicCredits")
    max_refresh, refresh = value("maxRefreshCredits"), value("refreshCredits")
    interval = data.get("refreshInterval") if isinstance(data.get("refreshInterval"), str) else ""
    refresh_label = INTERVALS.get(interval.strip().lower(), "Refresh")
    windows = []
    if max_refresh is not None and max_refresh > 0 and refresh is not None:
        windows.append(window("refresh", refresh_label, remaining=min(max_refresh, max(0, refresh)), limit=max_refresh, reset_at=reset))
    if monthly is not None and monthly > 0 and periodic is not None:
        windows.append(window("monthly", "Month", remaining=min(monthly, max(0, periodic)), limit=monthly))
    total = num(data.get("totalCredits"), allow_negative=True)
    return ok(windows, balances=[balance("credits", "Credits", total, unit="credits")])
