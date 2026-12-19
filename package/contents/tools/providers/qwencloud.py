# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's qwencloud-team.ts and QwenCloudUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Qwen Cloud (home.qwencloud.com): Team credit pool or Individual Token Plan windows.

Both read the signed-in Qwen Cloud console with a pasted session cookie.
Team comes first: user-info yields the sec_token, LoadHumanInfo the optional
billing selector, and GetSeatSubscriptionSummary the credit pool. Without an
active Team plan the Individual plan's 5-hour, weekly, and monthly ratios come
from the tokenplan/personal/api/v2 APIs on cs-data.qwencloud.com.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ._aliyun import (
    ConsoleError,
    as_time,
    cornerstone,
    csrf_headers,
    expand,
    gateway_params,
    gateway_url,
    personal_usage,
    resolve_sec_token,
    team_summary,
    token_plan_record,
    validated_payload,
)
from ._sdk import Context, ok, window

SPEC = {
    "id": "qwencloud",
    "name": "Qwen Cloud",
    "shortName": "Q",
    "symbol": "qwencloud-symbolic.svg",
    "url": "https://home.qwencloud.com/billing/subscription/token-plan-individual",
    "defaultDetail": "Paste a Qwen Cloud cookie to read the Token Plan",
    "auth": "web",
    "setup": "cookie in providers.json (from home.qwencloud.com), or QWEN_CLOUD_COOKIE",
    "source": "POST https://home.qwencloud.com/data/api.json GetSeatSubscriptionSummary (Team), "
              "https://cs-data.qwencloud.com/data/api.json tokenplan/personal/api/v2/usage (Individual)",
    "values": "Team: credits used of the pool with the cycle reset; Individual: 5-hour, weekly, and monthly usage",
    "icon": {"from": "Lobe Icons qwen.svg", "license": "MIT", "mark": "Qwen logo", "owner": "Alibaba Cloud"},
}

NAME = "Qwen Cloud"
BASE = "https://home.qwencloud.com"
DATA_BASE = "https://cs-data.qwencloud.com"
TEAM_PAGE = BASE + "/analytics/token-plan/team"
DASHBOARD = BASE + "/billing/subscription/token-plan-individual"
TEAM_PRODUCT = "sfm_tokenplanteams_dp_intl"
INDIVIDUAL_PRODUCT = "sfm_tokenplansolo_public_intl"
PERSONAL_API = "zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/"
ACTION = "IntlBroadScopeAspnGateway"
COOKIE_DOMAINS = ("qwencloud.com", "home.qwencloud.com", "account.qwencloud.com", "signin.qwencloud.com",
                  "www.qwencloud.com", "alibabacloud.com", "account.alibabacloud.com", "aliyun.com",
                  "console.aliyun.com")
# Only a sign-in ticket proves a session; locale and CSRF cookies exist while logged out.
TICKETS = ("login_aliyunid_ticket", "login_qwencloud_ticket", "qwen_sso_ticket")
LOGIN_CODES = ("ConsoleNeedLogin", "BailianGateway.Login.NotLogined", "NO_LOGIN")
LOGIN = f"{NAME} login required; sign in again and paste a fresh Cookie header"


# --- Team ----------------------------------------------------------------------


def unsupported(field: str) -> ConsoleError:
    return ConsoleError("parse", f"Unsupported {NAME} Team {field}; check the usage dashboard")


def credit(value: Any) -> float:
    if isinstance(value, bool) or not (isinstance(value, (int, float))
                                       or (isinstance(value, str) and re.fullmatch(r"\d+(?:\.\d+)?", value))):
        raise unsupported("credit count")
    number = float(value)
    if not (0 <= number <= 2 ** 53 - 1):
        raise unsupported("credit count")
    return number


def team_json(response: Any) -> dict:
    if response.error:
        raise ConsoleError("network", f"{NAME} request failed: {response.error}")
    if response.status in (401, 403):
        raise ConsoleError("login", f"{NAME} Team session expired; paste a fresh Cookie header")
    if response.status == 429:
        raise ConsoleError("rate", f"{NAME} Team rate limit reached")
    if response.status != 200:
        raise ConsoleError("api", f"{NAME} Team returned HTTP {response.status}")
    root = response.data
    if not isinstance(root, dict):
        raise unsupported("response")
    if root.get("code") in LOGIN_CODES:
        raise ConsoleError("login", LOGIN)
    return root


def fetch_team(ctx: Context, cookie: str) -> dict[str, Any] | None:
    """The Team credit pool, or None when the account has no active Team plan."""
    headers = {"Accept": "application/json", "Referer": TEAM_PAGE, "Cookie": cookie}
    info = team_json(ctx.get(BASE + "/tool/user/info.json", headers=headers))
    token = info.get("data", {}).get("secToken") if isinstance(info.get("data"), dict) else None
    if not isinstance(token, str) or not token.strip():
        raise ConsoleError("login", LOGIN)

    def rpc(product: str, action: str, params: dict[str, str], region: str) -> dict:
        form = {"product": product, "action": action, "sec_token": token, "region": region,
                "params": json.dumps(params, separators=(",", ":"))}
        if action == "GetSeatSubscriptionSummary":
            form["language"] = "zh-CN"
        root = team_json(ctx.post(f"{BASE}/data/api.json?product={product}&action={action}",
                                  headers={**headers, "Origin": BASE}, form=form))
        result = root.get("data") if isinstance(root.get("data"), dict) else None
        if root.get("successResponse") is False or (result is not None and result.get("Success") is False):
            raise ConsoleError("api", f"{NAME} Team {action} failed")
        if (root.get("successResponse") is not True and root.get("code") != "200") or not result:
            raise unsupported("gateway envelope")
        return result

    # The console discovers this billing selector; it is not the login UID.
    human = rpc("ea-service", "LoadHumanInfo", {}, "ap-southeast-1")
    seller = human.get("Data", {}).get("SellerInfoDto") if isinstance(human.get("Data"), dict) else None
    nbid = seller.get("Nbid") if isinstance(seller, dict) else None
    params = {"productCode": TEAM_PRODUCT}
    if nbid not in (None, ""):
        if not isinstance(nbid, str) or not nbid.strip():
            raise unsupported("billing selector")
        params["Nbid"] = nbid
    summary = rpc("BssOpenAPI-V3", "GetSeatSubscriptionSummary", params, "cn-hangzhou")
    data = {} if summary.get("Data") is None else summary.get("Data")
    if not isinstance(data, dict):
        raise unsupported("subscription")
    if not data:
        return None
    groups = data.get("SubscriptionGroupList")
    if not isinstance(groups, list):
        raise unsupported("subscription groups")
    if not groups:
        return None
    start, end = credit(data.get("StartTime")), credit(data.get("EndTime"))
    if start != int(start) or end != int(end) or start <= 0 or end <= start:
        raise unsupported("subscription period")
    now = ctx.now().timestamp() * 1000
    if not start <= now < end:
        return None
    if data.get("ProductCode") != TEAM_PRODUCT:
        raise unsupported("subscription product")
    if len(groups) != 1:
        raise unsupported("multiple credit pools")
    group = groups[0] if isinstance(groups[0], dict) else None
    if group is None or not isinstance(group.get("EquityList"), list):
        raise unsupported("credit equity")
    equities = [e for e in group["EquityList"] if isinstance(e, dict) and e.get("EquityCode") == "credit_value"]
    if len(equities) != 1:
        raise unsupported("credit equity")
    total, remaining = credit(equities[0].get("TotalValue")), credit(equities[0].get("SurplusValue"))
    if total <= 0 or remaining > total:
        raise unsupported("credit count")
    reset = None
    if group.get("NextCycleFlushTime") is not None:
        millis = credit(group["NextCycleFlushTime"])
        if millis != int(millis) or millis <= 0:
            raise unsupported("cycle reset")
        reset = as_time(millis)
    spec = group.get("SpecType")
    known = isinstance(spec, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", spec)
    plan = f"{spec[0].upper()}{spec[1:]} Team" if known else "Team Token Plan"
    assigned, seats = group.get("SubscriptionAssignedNumber"), group.get("SubscriptionTotalNumber")
    if (isinstance(assigned, int) and isinstance(seats, int) and not isinstance(assigned, bool)
            and not isinstance(seats, bool) and 0 <= assigned <= seats):
        plan += f", {assigned}/{seats} seats"
    credits = window("credits", "Credits", used=total - remaining, limit=total,
                     reset_at=reset.isoformat() if reset else None)
    return ok([credits], detail=plan, source_url=TEAM_PAGE)


# --- Individual ----------------------------------------------------------------


def looks_like_login(html: str) -> bool:
    lowered = html.lower()
    return ("passport.alibabacloud.com" in lowered or "signin.aliyun.com" in lowered
            or "account.alibabacloud.com/login" in lowered or "login.qwencloud.com" in lowered
            or ("login" in lowered and "password" in lowered and "sign in" in lowered))


def individual_api(ctx: Context, cookie: str, token: str, api: str, data: dict[str, Any]) -> bytes:
    data = {**data, "cornerstoneParam": cornerstone(DASHBOARD, "home.qwencloud.com", "QWENCLOUD", cookie)}
    form = {"product": "sfm_bailian", "action": ACTION, "sec_token": token, "region": "ap-southeast-1",
            "language": "en-US", "params": gateway_params(PERSONAL_API + api, data)}
    headers = {"Accept": "application/json, text/plain, */*", "Cookie": cookie, "Origin": BASE,
               "Referer": DASHBOARD, "X-Requested-With": "XMLHttpRequest", **csrf_headers(cookie)}
    response = ctx.post(gateway_url(DATA_BASE, ACTION, "sfm_bailian", PERSONAL_API + api), headers=headers, form=form)
    if response.error:
        raise ConsoleError("network", f"{NAME} request failed: {response.error}")
    if response.status in (401, 403):
        raise ConsoleError("credentials", f"{NAME} rejected the session; paste a fresh Cookie header")
    if response.status != 200:
        raise ConsoleError("api", f"{NAME} usage API error: HTTP {response.status}")
    return response.body


def fetch_individual(ctx: Context, cookie: str) -> dict[str, Any]:
    token = resolve_sec_token(ctx, cookie, DASHBOARD, BASE + "/tool/user/info.json",
                              order=("html", "cookie", "user_info"), csrf=True,
                              user_info_keys=("secToken", "sec_token", "csrfToken", "token"),
                              is_login_page=looks_like_login)
    if not token:
        raise ConsoleError("login", LOGIN)
    usage = individual_api(ctx, cookie, token, "usage", {})
    try:
        subscription = json.loads(individual_api(ctx, cookie, token, "subscription",
                                                 {"commodityCode": INDIVIDUAL_PRODUCT}))
    except (ConsoleError, ValueError):
        subscription = None  # only names the tier
    try:
        parsed = expand(json.loads(usage))
    except ValueError:
        parsed = None
    snapshot = personal_usage(parsed, subscription) if parsed is not None else None
    if snapshot is None:
        # Older accounts answer with the Alibaba subscription-summary envelope.
        snapshot = team_summary(NAME, validated_payload(NAME, usage))
    return token_plan_record(snapshot, DASHBOARD)


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(COOKIE_DOMAINS, required=TICKETS, env=("QWEN_CLOUD_COOKIE",))
    if not cookie:
        return None
    team_failure: ConsoleError | None = None
    try:
        team = fetch_team(ctx, cookie)
        if team is not None:
            return team
    except ConsoleError as failure:
        team_failure = failure
    try:
        return fetch_individual(ctx, cookie)
    except ConsoleError as failure:
        # A Team failure says more than the Individual one it fell back to.
        return (team_failure or failure).record()
