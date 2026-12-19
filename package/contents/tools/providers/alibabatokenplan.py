# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's AlibabaTokenPlanUsageFetcher.swift and AlibabaTokenPlanCLIUsageFetcher.swift
# (https://github.com/steipete/CodexBar, MIT).
"""Alibaba Token Plan: Team credit pools and Personal/Solo rolling windows.

Two sources, tried in this order unless `source` picks one:

- The Bailian CLI (`bl`): Team runs `bl token-plan list-seats` page by page
  and adds up the current credit cycle of every active seat (read-only
  AccessKey login); Personal/Solo runs `bl console call` against the
  personal usage API (console login).
- The Model Studio / Bailian console with a pasted session cookie: Team
  reads BssOpenAPI GetSubscriptionSummary, Personal/Solo the
  tokenplan/personal/api/v2 usage and subscription APIs.

The region setting picks both the console (International or China mainland)
and the variant (Team or Personal/Solo), as CodexBar's does.
"""

from __future__ import annotations

import json
import math
from typing import Any

from ._aliyun import (
    ALIYUN_COOKIE_DOMAINS,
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
from ._sdk import BROWSER_UA, Context, error, unauthenticated

SPEC = {
    "id": "alibabatokenplan",
    "name": "Alibaba Token Plan",
    "shortName": "AT",
    "symbol": "alibabatokenplan-symbolic.svg",
    "url": "https://modelstudio.console.alibabacloud.com/ap-southeast-1/?tab=plan#/efm/subscription/token-plan",
    "defaultDetail": "Sign in with the Bailian CLI or paste a console cookie to read the Token Plan",
    "auth": "cli",
    "setup": "region \"intl\" (default), \"cn\", \"intl-personal\", or \"cn-personal\"; the Bailian CLI `bl` "
             "(Team: bl auth login --open-api with read-only AK/SK; Personal: bl auth login --oauth), or "
             "cookie in providers.json / ALIBABA_TOKEN_PLAN_COOKIE; source \"auto\" (default), \"cli\", or \"web\"",
    "source": "bl token-plan list-seats / bl console call; or POST /data/api.json GetSubscriptionSummary "
              "(Team) and tokenplan/personal/api/v2/usage (Personal) on the Bailian console",
    "values": "Team: credits used of the pool with the cycle reset; Personal: 5-hour, weekly, and monthly usage",
    "icon": {"from": "Lobe Icons bailian.svg", "license": "MIT", "mark": "Alibaba Cloud Model Studio (Bailian) logo",
             "owner": "Alibaba Cloud"},
}

NAME = "Alibaba Token Plan"
GATEWAYS = {
    "intl": {"gateway": "https://modelstudio.console.alibabacloud.com",
             "rpc": "https://bailian-singapore-cs.alibabacloud.com", "action": "IntlBroadScopeAspnGateway",
             "regionId": "ap-southeast-1", "site": "MODELSTUDIO_ALBABACLOUD",  # Alibaba's own spelling
             "cliSite": "international", "dashscope": "https://dashscope-intl.aliyuncs.com"},
    "cn": {"gateway": "https://bailian.console.aliyun.com", "rpc": "https://bailian-cs.console.aliyun.com",
           "action": "BroadScopeAspnGateway", "regionId": "cn-beijing", "site": "BAILIAN_ALIYUN",
           "cliSite": "domestic", "dashscope": "https://dashscope.aliyuncs.com"},
}
PRODUCTS = {("intl", False): "sfm_tokenplanteams_dp_intl", ("cn", False): "sfm_tokenplanteams_dp_cn",
            ("intl", True): "sfm_tokenplansolo_public_intl", ("cn", True): "sfm_tokenplansolo_public_cn"}
PERSONAL_API = "zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/"
# What the Bailian CLI may see of the environment: no keys, cookies, or cloud credentials.
CLI_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
           "http_proxy", "https_proxy", "all_proxy", "no_proxy")
CLI_TIMEOUT = 15
TEAM_PAGE_SIZE = 10
MAX_TEAM_SEATS = 1000
CLI_FAILED = "Bailian CLI could not load Token Plan usage; sign in with 'bl' and try again"
CLI_INVALID = "Bailian CLI returned an unsupported Token Plan usage response"


def variant(ctx: Context) -> tuple[str, bool]:
    """(gateway, personal) from region: intl, cn, intl-personal, cn-personal."""
    raw = str(ctx.setting("region", (), "intl")).strip().strip("'\"").lower()
    personal = "personal" in raw or "solo" in raw
    china = raw.startswith(("cn", "china", "mainland"))
    return ("cn" if china else "intl"), personal


def dashboard(gateway: str, personal: bool) -> str:
    spec = GATEWAYS[gateway]
    path = spec["regionId"] + ("/" if gateway == "intl" else "")
    return f"{spec['gateway']}/{path}?tab=plan#/efm/subscription/token-plan" + ("/personal" if personal else "")


# --- Bailian CLI -------------------------------------------------------------


def run_cli(ctx: Context, binary: str, args: list[str], env: dict[str, str]) -> str:
    result = ctx.run([binary, *args], timeout=CLI_TIMEOUT, env=env)
    if result is None:
        raise ConsoleError("cli", "Bailian CLI did not finish; try again later")
    if result.returncode != 0:
        raise ConsoleError("cli-exit", result.stderr or "")
    return result.stdout


def team_page(stdout: str, page_no: int) -> dict:
    try:
        page = json.loads(stdout)
    except ValueError:
        raise ConsoleError("cli", CLI_INVALID)
    data = page.get("Data") if isinstance(page, dict) else None
    items = data.get("Items") if isinstance(data, dict) else None
    total = data.get("Total") if isinstance(data, dict) else None
    if (page.get("Success") is not True or not isinstance(items, list) or isinstance(total, bool)
            or not isinstance(total, int) or not 0 <= total <= MAX_TEAM_SEATS or data.get("PageNo") != page_no
            or data.get("PageSize") != TEAM_PAGE_SIZE or len(items) > TEAM_PAGE_SIZE):
        raise ConsoleError("cli", CLI_INVALID)
    return data


def _ms(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def team_usage(seats: list[Any], now_ms: float) -> dict[str, Any]:
    """Credits of the current cycle, summed over every active seat."""
    seen: set[str] = set()
    total = remaining = 0.0
    cycle_ends: set[float] = set()
    for seat in seats:
        seat_id = seat.get("SeatId") if isinstance(seat, dict) else None
        if not isinstance(seat_id, str) or not seat_id or seat_id in seen:
            raise ConsoleError("cli", CLI_INVALID)
        seen.add(seat_id)
        if seat.get("Status") != "NORMAL":
            continue
        start, end = _ms(seat.get("StartTime")), _ms(seat.get("EndTime"))
        if start is None or end is None or start <= 0 or end <= start:
            raise ConsoleError("cli", CLI_INVALID)
        if not start <= now_ms < end:
            continue
        # One current equity per seat; resource packs and past cycles are not added.
        equity_list = seat.get("EquityList")
        if not isinstance(equity_list, list):
            raise ConsoleError("cli", CLI_INVALID)
        credits = [e for e in equity_list if isinstance(e, dict) and e.get("EquityType") == "CREDITS"]
        if len(credits) != 1:
            raise ConsoleError("cli", CLI_INVALID)
        equity = credits[0]
        cycle_start, cycle_end = _ms(equity.get("CycleStartTime")), _ms(equity.get("CycleEndTime"))
        seat_total, seat_left = _ms(equity.get("CycleTotalValue")), _ms(equity.get("CycleSurplusValue"))
        if (cycle_start is None or cycle_end is None or cycle_start <= 0 or not cycle_start <= now_ms < cycle_end
                or seat_total is None or seat_left is None or seat_total < 0 or not 0 <= seat_left <= seat_total):
            raise ConsoleError("cli", CLI_INVALID)
        total += seat_total
        remaining += seat_left
        cycle_ends.add(cycle_end)
    if total <= 0:
        raise ConsoleError("cli", CLI_INVALID)
    # Seats on different cycles have no single reset time.
    reset = as_time(next(iter(cycle_ends))) if len(cycle_ends) == 1 else None
    return {"plan": "Token Plan", "used": total - remaining, "total": total, "remaining": remaining,
            "reset": reset, "count": None}


def fetch_cli(ctx: Context, binary: str, gateway: str, personal: bool) -> dict[str, Any]:
    env = {key: ctx.env[key] for key in CLI_ENV if ctx.env.get(key)}
    if not personal:
        # list-seats picks its OpenAPI region from the model base URL.
        env["BAILIAN_BASE_URL"] = env["DASHSCOPE_BASE_URL"] = GATEWAYS[gateway]["dashscope"]
        seats: list[Any] = []
        expected: int | None = None
        for page_no in range(1, MAX_TEAM_SEATS // TEAM_PAGE_SIZE + 1):
            data = team_page(run_cli(ctx, binary, [
                "token-plan", "list-seats", "--page-no", str(page_no), "--page-size", str(TEAM_PAGE_SIZE),
                "--output", "json"], env), page_no)
            if expected is not None and data["Total"] != expected:
                raise ConsoleError("cli", CLI_INVALID)
            expected = data["Total"]
            seats.extend(data["Items"])
            if len(seats) > expected or (len(seats) < expected and len(data["Items"]) != TEAM_PAGE_SIZE):
                raise ConsoleError("cli", CLI_INVALID)
            if len(seats) == expected:
                break
        return team_usage(seats, ctx.now().timestamp() * 1000)

    stdout = run_cli(ctx, binary, [
        "console", "call", "--api", PERSONAL_API + "usage", "--data", "{}",
        "--console-region", GATEWAYS[gateway]["regionId"], "--console-site", GATEWAYS[gateway]["cliSite"],
        "--output", "json"], env)
    try:
        parsed = json.loads(stdout)
    except ValueError:
        parsed = None
    snapshot = personal_usage(expand(parsed), default_plan="Token Plan", strict=True) \
        if isinstance(parsed, dict) else None
    if snapshot is None:
        raise ConsoleError("cli", CLI_INVALID)
    return snapshot


def cli_failure(failure: ConsoleError, gateway: str, personal: bool) -> dict[str, Any]:
    if failure.kind != "cli-exit":
        return error(failure.detail)
    if personal:
        try:
            detail = json.loads(failure.detail).get("error") or {}
        except (ValueError, AttributeError):
            detail = {}
        hint = detail.get("hint") if isinstance(detail, dict) and detail.get("code") == 3 else None
        if isinstance(hint, str) and ("bl auth login --oauth" in hint or "bl auth login --console" in hint):
            command = "bl auth login " + ("--oauth" if "--oauth" in hint else "--console")
            if gateway == "intl":
                command += " --console-site international"
            return unauthenticated(f"Sign in to Bailian with '{command}' and try again")
    return error(CLI_FAILED)


# --- console session ---------------------------------------------------------


def post(ctx: Context, url: str, cookie: str, gateway: str, personal: bool, form: dict[str, str],
         accept: str) -> bytes:
    headers = {"Accept": accept, "Cookie": cookie, "X-Requested-With": "XMLHttpRequest", "User-Agent": BROWSER_UA,
               "Origin": GATEWAYS[gateway]["gateway"], "Referer": dashboard(gateway, personal), **csrf_headers(cookie)}
    response = ctx.post(url, headers=headers, form=form)
    if response.error:
        raise ConsoleError("network", f"{NAME} request failed: {response.error}")
    if response.status in (401, 403):
        raise ConsoleError("login", f"{NAME} login required; sign in again and paste a fresh Cookie header")
    if response.status == 429:
        raise ConsoleError("rate", "Rate limited; try again later")
    if response.status != 200:
        raise ConsoleError("api", f"{NAME} API error: HTTP {response.status}")
    return response.body


def personal_api(ctx: Context, cookie: str, gateway: str, token: str | None, api: str,
                 data: dict[str, Any]) -> bytes:
    spec = GATEWAYS[gateway]
    url = dashboard(gateway, True)
    data = {**data, "cornerstoneParam": cornerstone(url, spec["gateway"].split("//", 1)[1], spec["site"], cookie,
                                                    switchUserType=3)}
    form = {"product": "sfm_bailian", "action": spec["action"], "region": spec["regionId"], "language": "en-US",
            "params": gateway_params(PERSONAL_API + api, data)}
    if token:
        form["sec_token"] = token
    return post(ctx, gateway_url(spec["rpc"], spec["action"], "sfm_bailian", PERSONAL_API + api), cookie, gateway,
                True, form, "application/json, text/plain, */*")


def fetch_web(ctx: Context, cookie: str, gateway: str, personal: bool) -> dict[str, Any]:
    spec = GATEWAYS[gateway]
    # Some accounts are refused without the dashboard's sec_token; others need only cookies.
    token = resolve_sec_token(ctx, cookie, dashboard(gateway, personal), f"{spec['gateway']}/tool/user/info.json",
                              navigate=True)
    if not personal:
        form = {"product": "BssOpenAPI-V3", "action": "GetSubscriptionSummary",
                "params": json.dumps({"ProductCode": PRODUCTS[(gateway, False)]}), "region": spec["regionId"]}
        if token:
            form["sec_token"] = token
        url = f"{spec['gateway']}/data/api.json?action=GetSubscriptionSummary&product=BssOpenAPI-V3&_tag="
        return team_summary(NAME, validated_payload(NAME, post(ctx, url, cookie, gateway, False, form, "*/*")))

    try:
        subscription = json.loads(personal_api(ctx, cookie, gateway, token, "subscription",
                                                {"commodityCode": PRODUCTS[(gateway, True)]}))
    except (ConsoleError, ValueError):
        subscription = None  # only names the tier
    # The usage API now and then answers "Success" without the windows; ask again.
    for _ in range(3):
        payload = validated_payload(NAME, personal_api(ctx, cookie, gateway, token, "usage", {}))
        snapshot = personal_usage(payload, subscription, default_plan="Personal")
        if snapshot is not None:
            return snapshot
    raise ConsoleError("unavailable", f"{NAME} usage is temporarily unavailable; it will refresh automatically")


def fetch(ctx: Context) -> dict[str, Any] | None:
    source = str(ctx.setting("source", (), "auto")).strip().lower()
    gateway, personal = variant(ctx)
    url = dashboard(gateway, personal)
    binary = ctx.which("bl") if source in ("auto", "cli") else None
    cookie = (ctx.cookie(ALIYUN_COOKIE_DOMAINS, required=("login_aliyunid_ticket",),
                         env=("ALIBABA_TOKEN_PLAN_COOKIE",)) if source in ("auto", "web") else None)
    if source == "cli" and not binary:
        return error("Bailian CLI 'bl' is not installed or not on PATH")
    if not binary and not cookie:
        return None

    cli_record = None
    if binary:
        try:
            return token_plan_record(fetch_cli(ctx, binary, gateway, personal), url)
        except ConsoleError as failure:
            cli_record = cli_failure(failure, gateway, personal)
        if not cookie:
            return cli_record
    try:
        return token_plan_record(fetch_web(ctx, cookie, gateway, personal), url)
    except ConsoleError as failure:
        return failure.record()
