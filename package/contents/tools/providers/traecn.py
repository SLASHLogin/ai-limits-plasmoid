# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's traecn.js (https://github.com/steipete/CodexBar, MIT).
"""Trae CN: the credit-pack summary of a trae.cn dashboard session.

The session cookie is exchanged on api.trae.cn for a short-lived Cloud-IDE
JWT (kept in memory for this refresh only), which then reads the account's
entitlement list with usage. Packs expire independently, so no single reset
is inferred; the active membership pack names the plan.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, Response, error, failure, ok, unauthenticated, window

SPEC = {
    "id": "traecn",
    "name": "Trae CN",
    "shortName": "T",
    "symbol": "traecn-symbolic.svg",
    "url": "https://www.trae.cn/dashboard#usage",
    "defaultDetail": "Paste a trae.cn session cookie to read usage",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header from an api.trae.cn dashboard request), "
             "or browser cookie import",
    "source": "POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken, then "
              "/trae/api/v2/pay/user_current_entitlement_list",
    "values": "Credits used of the total across all credit packs, with plan name",
    "icon": {"from": "Lobe Icons trae.svg", "license": "MIT", "mark": "Trae logo", "owner": "ByteDance"},
}

API = "https://api.trae.cn"
SIGN_IN = "Trae CN session expired; sign in at trae.cn again"
MALFORMED = "Trae CN usage response format changed"


def rejected(response: Response) -> bool:
    return response.status in (401, 403) or 300 <= response.status < 400


def finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value >= 0 and value != float("inf")


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["trae.cn", "api.trae.cn"])
    if not cookie:
        return None
    headers = {"Cookie": cookie, "Origin": "https://www.trae.cn", "Referer": "https://www.trae.cn/"}

    token_response = ctx.post(f"{API}/cloudide/api/v3/common/GetUserToken", headers=headers, json_body={}, timeout=15)
    if rejected(token_response):
        return unauthenticated(SIGN_IN)
    if not token_response.ok:
        return failure(token_response, "Trae CN token request")
    result = token_response.data.get("Result") if isinstance(token_response.data, dict) else None
    token = result.get("Token") if isinstance(result, dict) else None
    if not isinstance(token, str) or not token.strip():
        return error(MALFORMED)

    usage_response = ctx.post(
        f"{API}/trae/api/v2/pay/user_current_entitlement_list",
        headers=dict(headers, Authorization=f"Cloud-IDE-JWT {token}"),
        json_body={"require_usage": True, "full_data": True},
        timeout=15,
    )
    if rejected(usage_response):
        return unauthenticated(SIGN_IN)
    if not usage_response.ok:
        return failure(usage_response, "Trae CN usage request")
    payload = usage_response.data
    if not isinstance(payload, dict):
        return error(MALFORMED)
    if payload.get("code") == 1001:
        return unauthenticated(SIGN_IN)
    summary = payload.get("usage_summary") if isinstance(payload.get("usage_summary"), dict) else {}
    total, used = summary.get("total_amount"), summary.get("consumed_amount")
    if payload.get("is_credits_billing") is not True or not finite(total) or not finite(used):
        return error(MALFORMED)

    packs = payload.get("user_entitlement_pack_list")
    packs = packs if isinstance(packs, list) else []
    plan = next((pack["display_desc"].strip() for pack in packs
                 if isinstance(pack, dict) and pack.get("group_type") == 0 and pack.get("status", 1) == 1
                 and isinstance(pack.get("display_desc"), str) and pack["display_desc"].strip()), None)
    if total <= 0:
        # Zero allowance: there is nothing to divide by, so no window.
        return ok(detail=f"{plan} · no credits" if plan else "No credits")
    return ok([window("credits", "Credits", used=min(used, total), limit=total)], detail=plan)
