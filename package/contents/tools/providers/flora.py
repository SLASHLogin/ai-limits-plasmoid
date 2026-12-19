# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's flora.js (https://github.com/steipete/CodexBar, MIT).
"""FLORA: a workspace's available balance and month-to-date spend.

The key needs billing permission on the workspace, and the workspace ID is
required: FLORA's workspace listing can come back empty for an API key, so it
is not discovered. The usage range is the current UTC month to today. The
balance is either the workspace pool or the caller's own allowance
(balance_scope); there is no allowance total or reset, so no meter.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._sdk import Context, balance, error, failure, forbidden, money, ok

SPEC = {
    "id": "flora",
    "name": "FLORA",
    "shortName": "F",
    "symbol": "flora-symbolic.svg",
    "url": "https://app.flora.ai",
    "defaultDetail": "Add a FLORA API key and workspace ID to read the balance",
    "auth": "api",
    "setup": "apiKey (with billing permission) and workspaceId (ws_…) in providers.json, or FLORA_API_KEY and FLORA_WORKSPACE_ID",
    "source": "GET https://app.flora.ai/api/v1/workspaces/{id}/usage",
    "values": "Available workspace balance and spend this month",
    "icon": {"from": "Lobe Icons flora.svg", "license": "MIT", "mark": "FLORA logo", "owner": "FLORA"},
}

UNRECOGNIZED = "FLORA returned an unrecognized workspace usage response"
UNAVAILABLE = {
    "entitlement_missing": "plan has no usage reporting",
    "permission_missing": "needs billing permission",
    "summary_unavailable": "totals not computed yet",
}


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("FLORA_API_KEY",))
    if not token:
        return None
    workspace = ctx.setting("workspaceId", ("FLORA_WORKSPACE_ID",))
    if not isinstance(workspace, str) or not workspace:
        return error("Add the FLORA workspaceId (ws_…) in providers.json or FLORA_WORKSPACE_ID")
    if not re.fullmatch(r"ws_[A-Za-z0-9]+", workspace):
        return error("The FLORA workspace ID must look like ws_…")

    today = ctx.now().date()
    response = ctx.get(
        f"https://app.flora.ai/api/v1/workspaces/{workspace}/usage",
        params={"start_date": today.replace(day=1).isoformat(), "end_date": today.isoformat()},
        bearer=token,
    )
    if response.status == 403:
        return forbidden("FLORA key needs billing permission on this workspace")
    if response.status == 404:
        return error("FLORA did not find this workspace ID")
    if not response.ok:
        return failure(response, "FLORA usage request")

    data = response.data
    if not isinstance(data, dict) or not _finite(data.get("available_cost")):
        return error(UNRECOGNIZED)
    currency = data.get("currency") if isinstance(data.get("currency"), str) and re.fullmatch(r"[A-Z]{3}", data["currency"]) else "USD"
    label = "Your allowance" if data.get("balance_scope") == "caller" else "Available"
    available = balance("available", label, data["available_cost"], currency)

    detail = None
    spend = data.get("spend") if isinstance(data.get("spend"), dict) else None
    if spend and spend.get("status") == "available":
        if not _finite(spend.get("total_cost")):
            return error(UNRECOGNIZED)
        detail = f"{money(spend['total_cost'], currency)} this month"
    elif spend and spend.get("status") == "unavailable":
        reason = spend.get("reason")
        detail = "Spend: " + (UNAVAILABLE.get(reason, "not reported") if isinstance(reason, str) else "not reported")
    return ok(balances=[available], detail=detail)
