# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's AlibabaCodingPlanUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Alibaba Coding Plan: the 5-hour, weekly, and monthly request quotas.

The supported path is the signed-in Model Studio (International) or Bailian
(China mainland) console: the dashboard yields a sec_token, and the console
RPC gateway answers queryCodingPlanInstanceInfoV2 with the plan's counters.
An API key is the fallback; Alibaba still answers it with ConsoleNeedLogin
for some accounts. A failure on the International console is retried once on
China mainland, as CodexBar does.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from ._aliyun import (
    ALIYUN_COOKIE_DOMAINS,
    ConsoleError,
    as_bool,
    as_dict,
    as_int,
    as_list,
    as_str,
    as_time,
    cornerstone,
    csrf_headers,
    expand,
    find,
    find_keyed,
    gateway_params,
    gateway_url,
    pick,
    resolve_sec_token,
)
from ._sdk import BROWSER_UA, Context, ok, period_label, window

SPEC = {
    "id": "alibaba",
    "name": "Alibaba",
    "shortName": "AC",
    "symbol": "alibaba-symbolic.svg",
    "url": "https://modelstudio.console.alibabacloud.com/ap-southeast-1/?tab=coding-plan#/efm/coding_plan",
    "defaultDetail": "Paste a Model Studio cookie or add an API key to read the Coding Plan",
    "auth": "web",
    "setup": "cookie in providers.json (Model Studio / Bailian console), or ALIBABA_CODING_PLAN_COOKIE; "
             "fallback apiKey, or ALIBABA_CODING_PLAN_API_KEY / ALIBABA_QWEN_API_KEY / DASHSCOPE_API_KEY; "
             "region \"international\" (default) or \"china\"",
    "source": "POST /data/api.json queryCodingPlanInstanceInfoV2 on bailian-singapore-cs.alibabacloud.com "
              "(bailian-cs.console.aliyun.com for China)",
    "values": "Coding Plan requests used in the 5-hour, weekly, and billing-month windows; plan name",
    "icon": {"from": "Lobe Icons bailian.svg", "license": "MIT", "mark": "Alibaba Cloud Model Studio (Bailian) logo",
             "owner": "Alibaba Cloud"},
}

QUOTA_API = "zeldaEasy.broadscope-bailian.codingPlan.queryCodingPlanInstanceInfoV2"
REGIONS: dict[str, dict[str, str]] = {
    "international": {
        "gateway": "https://modelstudio.console.alibabacloud.com",
        "rpc": "https://bailian-singapore-cs.alibabacloud.com",
        "action": "IntlBroadScopeAspnGateway",
        "site": "MODELSTUDIO_ALIBABACLOUD",
        "commodity": "sfm_codingplan_public_intl",
        "regionId": "ap-southeast-1",
        "tab": "coding-plan",
    },
    "china": {
        "gateway": "https://bailian.console.aliyun.com",
        "rpc": "https://bailian-cs.console.aliyun.com",
        "action": "BroadScopeAspnGateway",
        "site": "BAILIAN_ALIYUN",
        "commodity": "sfm_codingplan_public_cn",
        "regionId": "cn-beijing",
        "tab": "model",
    },
}
ALIASES = {"intl": "international", "global": "international", "cn": "china", "mainland": "china",
           "china-mainland": "china"}
NAME = "Alibaba Coding Plan"
LOGIN = f"{NAME} console login required; sign in to Model Studio / Bailian and paste a fresh Cookie header"
INACTIVE = ("EXPIRED", "INVALID", "INACTIVE", "DISABLED", "TERMINATED", "STOPPED")


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", (), "international")).strip().strip("'\"").lower()
    raw = ALIASES.get(raw, raw)
    return raw if raw in REGIONS else "international"


def referer(spec: dict[str, str]) -> str:
    return f"{spec['gateway']}/{spec['regionId']}/?tab={spec['tab']}"


def dashboard(spec: dict[str, str]) -> str:
    return referer(spec) + "#/efm/coding_plan"


# --- parsing -----------------------------------------------------------------


def instances(payload: Any) -> list[dict]:
    found = find(payload, ("codingPlanInstanceInfos", "coding_plan_instance_infos"), as_list) or []
    return [item for item in found if isinstance(item, dict)]


def active_score(source: dict, now: Any) -> int:
    status = pick(source, ("status", "instanceStatus"), as_str)
    if status:
        if status.upper() in ("VALID", "ACTIVE"):
            return 3
        if status.upper() in INACTIVE:
            return -1
    active = pick(source, ("isActive", "active"), as_bool)
    if active is not None:
        return 3 if active else -1
    expiry = pick(source, ("endTime", "periodEndTime", "expireTime", "expirationTime"), as_time)
    return 1 if expiry is not None and expiry > now else 0


def selected(items: list[dict], now: Any) -> tuple[dict | None, bool]:
    best, best_score = (items[0] if items else None), 0
    for item in items:
        score = active_score(item, now)
        if score > best_score:
            best, best_score = item, score
    return best, best_score > 0


def quota_info(payload: Any) -> dict | None:
    return (find(payload, ("codingPlanQuotaInfo", "coding_plan_quota_info"), as_dict, arrays=False)
            or find_keyed(payload, ("per5HourUsedQuota", "per5HourTotalQuota", "perWeekUsedQuota",
                                    "perWeekTotalQuota", "perBillMonthUsedQuota", "perBillMonthTotalQuota")))


def plan_name(payload: Any) -> str | None:
    keys = ("planName", "plan_name", "instanceName", "instance_name", "packageName", "package_name")
    for info in instances(payload):
        name = pick(info, keys, as_str)
        if name:
            return name
    return find(payload, ("planName", "plan_name", "packageName", "package_name"), as_str)


def parse(body: bytes, now: Any, api_mode: bool) -> dict[str, Any]:
    try:
        payload = expand(json.loads(body.decode("utf-8", errors="replace")))
    except ValueError:
        raise ConsoleError("parse", f"{NAME} answered with invalid JSON")
    if not isinstance(payload, dict):
        raise ConsoleError("parse", f"{NAME} answered with an unexpected payload")

    status = find(payload, ("statusCode", "status_code", "code"), as_int)
    if status not in (None, 0, 200):
        message = find(payload, ("statusMessage", "status_msg", "message", "msg"), as_str) or f"status code {status}"
        lowered = message.lower()
        if status in (401, 403) or "api key" in lowered or "unauthorized" in lowered:
            raise ConsoleError("credentials", "Credential rejected; update it in providers.json")
        raise ConsoleError("api", f"{NAME} API error: {message}")
    code = (find(payload, ("code", "status", "statusCode"), as_str) or "").lower()
    message = (find(payload, ("message", "msg", "statusMessage"), as_str) or "").lower()
    unavailable = ConsoleError("unavailable", f"{NAME} quota is not available to API keys for this account or "
                                              "region; paste a console Cookie header instead")
    if "login" in code or "log in" in message or "login" in message:
        raise unavailable if api_mode else ConsoleError("login", LOGIN)
    if api_mode and ("console session" in message or "api key mode may be unavailable" in message):
        raise unavailable

    items = instances(payload)
    instance, active = selected(items, now)
    # An active plan must never inherit another instance's counters.
    scoped = len(items) > 1 and active
    quota = (quota_info(instance) if instance is not None else None) or (None if scoped else quota_info(payload))
    name = (plan_name(instance) if instance is not None else None) or plan_name(payload)
    if quota is not None:
        def number(*keys: str) -> int | None:
            return pick(quota, keys, as_int)

        def when(*keys: str) -> Any:
            return pick(quota, keys, as_time)

        snapshot = {
            "plan": name,
            "five": (number("per5HourUsedQuota", "perFiveHourUsedQuota"),
                     number("per5HourTotalQuota", "perFiveHourTotalQuota"),
                     when("per5HourQuotaNextRefreshTime", "perFiveHourQuotaNextRefreshTime")),
            "week": (number("perWeekUsedQuota"), number("perWeekTotalQuota"), when("perWeekQuotaNextRefreshTime")),
            "month": (number("perBillMonthUsedQuota", "perMonthUsedQuota"),
                      number("perBillMonthTotalQuota", "perMonthTotalQuota"),
                      when("perBillMonthQuotaNextRefreshTime", "perMonthQuotaNextRefreshTime")),
        }
        if any(snapshot[key][1] is not None for key in ("five", "week", "month")):
            return snapshot
    if (active or (instance is None and active_score(payload, now) > 0)) and name:
        # The plan is live but the payload carries no counters: show it, invent nothing.
        return {"plan": name, "five": None, "week": None, "month": None}
    if quota is None:
        raise ConsoleError("parse", f"{NAME} answered without quota data")
    raise ConsoleError("parse", f"{NAME} answered without quota windows")


def five_hour_reset(raw: Any, now: Any) -> Any:
    """A 5h refresh time already in the past means the next one, 5h later."""
    if raw is None:
        return None
    if (raw - now).total_seconds() >= 60:
        return raw
    shifted = raw + timedelta(hours=5)
    return shifted if (shifted - now).total_seconds() >= 60 else now + timedelta(hours=5)


def record(snapshot: dict[str, Any], now: Any, source_url: str) -> dict[str, Any]:
    windows = []
    for key, label in (("five", period_label(300)), ("week", period_label(10080)), ("month", "Month")):
        values = snapshot.get(key)
        if not values or values[0] is None or values[1] is None or values[1] <= 0:
            continue
        used, total, reset = values
        if key == "five":
            reset = five_hour_reset(reset, now)
        windows.append(window(key, label, used=max(0, min(used, total)), limit=total,
                              reset_at=reset.isoformat() if reset else None))
    return ok(windows, detail=snapshot.get("plan"), source_url=source_url)


# --- requests ----------------------------------------------------------------


def checked(response: Any, api_mode: bool) -> bytes:
    if response.error:
        raise ConsoleError("network", f"{NAME} request failed: {response.error}")
    if response.status in (401, 403):
        if api_mode:
            raise ConsoleError("credentials", "Credential rejected; update it in providers.json")
        raise ConsoleError("login", LOGIN)
    if response.status == 429:
        raise ConsoleError("rate", "Rate limited; try again later")
    if response.status != 200:
        raise ConsoleError("api", f"{NAME} API error: HTTP {response.status}")
    return response.body


def fetch_web(ctx: Context, cookie: str, name: str) -> dict[str, Any]:
    spec = REGIONS[name]
    token = resolve_sec_token(ctx, cookie, dashboard(spec), f"{spec['gateway']}/tool/user/info.json")
    if not token:
        raise ConsoleError("login", LOGIN)
    data = {
        "queryCodingPlanInstanceInfoRequest": {"commodityCode": spec["commodity"], "onlyLatestOne": True},
        "cornerstoneParam": cornerstone(dashboard(spec), spec["gateway"].split("//", 1)[1], spec["site"], cookie),
    }
    headers = {"Accept": "*/*", "Cookie": cookie, "X-Requested-With": "XMLHttpRequest", "User-Agent": BROWSER_UA,
               "Origin": spec["gateway"], "Referer": referer(spec), **csrf_headers(cookie)}
    response = ctx.post(gateway_url(spec["rpc"], spec["action"], "sfm_bailian", QUOTA_API), headers=headers,
                        form={"params": gateway_params(QUOTA_API, data), "region": spec["regionId"],
                              "sec_token": token})
    return parse(checked(response, False), ctx.now(), False)


def fetch_api(ctx: Context, key: str, name: str) -> dict[str, Any]:
    spec = REGIONS[name]
    url = (f"{spec['gateway']}/data/api.json?action={QUOTA_API}&product=broadscope-bailian"
           f"&api=queryCodingPlanInstanceInfoV2&currentRegionId={spec['regionId']}")
    headers = {"x-api-key": key, "X-DashScope-API-Key": key, "User-Agent": BROWSER_UA, "Origin": spec["gateway"],
               "Referer": dashboard(spec)}
    response = ctx.post(url, bearer=key, headers=headers,
                        json_body={"queryCodingPlanInstanceInfoRequest": {"commodityCode": spec["commodity"]}})
    return parse(checked(response, True), ctx.now(), True)


def host_style(failure: ConsoleError) -> bool:
    return failure.kind == "api" and ("HTTP 404" in failure.detail or "HTTP 403" in failure.detail)


def retry_elsewhere(failure: ConsoleError) -> bool:
    """Credential, host-style, and missing-quota failures on International are retried on China mainland."""
    if failure.kind in ("login", "credentials"):
        return True
    return host_style(failure) or (failure.kind == "parse" and "without quota" in failure.detail)


def with_region_retry(load: Any, name: str) -> tuple[dict[str, Any], str]:
    try:
        return load(name), name
    except ConsoleError as failure:
        if name != "international" or not retry_elsewhere(failure):
            raise
    return load("china"), "china"


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(ALIYUN_COOKIE_DOMAINS, required=("login_aliyunid_ticket",),
                        env=("ALIBABA_CODING_PLAN_COOKIE",))
    key = ctx.secret("apiKey", env=("ALIBABA_CODING_PLAN_API_KEY", "ALIBABA_QWEN_API_KEY", "DASHSCOPE_API_KEY"))
    if not cookie and not key:
        return None
    name = region(ctx)
    now = ctx.now()

    web_failure: ConsoleError | None = None
    if cookie:
        try:
            snapshot, used_region = with_region_retry(lambda target: fetch_web(ctx, cookie, target), name)
            return record(snapshot, now, dashboard(REGIONS[used_region]))
        except ConsoleError as failure:
            web_failure = failure
            # A parse failure would repeat on the API path; a dead session or host might not.
            if not key or not (failure.kind in ("login", "credentials", "network") or host_style(failure)):
                return failure.record()
    try:
        snapshot, used_region = with_region_retry(lambda target: fetch_api(ctx, key, target), name)
        return record(snapshot, now, dashboard(REGIONS[used_region]))
    except ConsoleError as failure:
        # "API keys cannot read this" says less than the console session's own failure.
        if web_failure is not None and failure.kind == "unavailable":
            return web_failure.record()
        return failure.record()
