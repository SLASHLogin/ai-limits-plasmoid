# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's OpenCodeUsageFetcher.swift, OpenCodeConsoleUsageFetcher.swift and
# OpenCodeWebParsing.swift (https://github.com/steipete/CodexBar, MIT).
"""OpenCode: the workspace's five-hour and weekly quota, or its pay-as-you-go spend.

Read with an opencode.ai browser session. Two session cookies exist while
workspaces migrate: `__Host-console_session` signs the JSON Console API
(/console/api/...), and `auth` signs the legacy SolidStart server functions
(POST/GET /_server). The Console is tried first when its cookie is present;
the legacy path is the fallback, exactly as CodexBar orders them.

The helpers below are shared with opencodego.py, which reads the same Console.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from typing import Any, Callable
from urllib.parse import urlencode

from ._sdk import (
    Context,
    balance,
    cookie_pairs,
    error,
    iso,
    money,
    num,
    ok,
    period_label,
    unauthenticated,
    window,
)

SPEC = {
    "id": "opencode",
    "name": "OpenCode",
    "shortName": "O",
    "symbol": "opencode-symbolic.svg",
    "url": "https://opencode.ai/auth",
    "defaultDetail": "Add an opencode.ai cookie to read usage",
    "auth": "web",
    "setup": "cookie (opencode.ai Cookie header with auth or __Host-console_session) in providers.json, "
             "or browser cookies; optional workspaceId or CODEXBAR_OPENCODE_WORKSPACE_ID",
    "source": "GET https://opencode.ai/console/api/go/status (Console), else the legacy /_server functions",
    "values": "5h and weekly quota; pay-as-you-go workspaces show spend and the Zen balance",
    "icon": {"from": "Lobe Icons opencode.svg", "license": "MIT", "mark": "OpenCode logo", "owner": "Anomaly Innovations, Inc."},
}

BASE = "https://opencode.ai"
COOKIE_DOMAINS = ["opencode.ai", "app.opencode.ai"]
LEGACY_COOKIES = ("auth", "__Host-auth")
CONSOLE_COOKIES = ("__Host-console_session",)
SESSION_COOKIES = LEGACY_COOKIES + CONSOLE_COOKIES

CONSOLE_ORGS = f"{BASE}/console/api/orgs"
CONSOLE_ORG_CURRENT = f"{BASE}/console/api/orgs/current"
CONSOLE_GO_STATUS = f"{BASE}/console/api/go/status"
CONSOLE_BILLING = f"{BASE}/console/api/billing/status"
CONSOLE_SUMMARY = f"{BASE}/console/api/usage/summary"
WORKSPACE_HEADER = "x-org-id"

WORKSPACES_SERVER_ID = "def39973159c7f0483d8793a822b8dbb10d067e12c65455fcb4608459ba0234f"
BILLING_SERVER_ID = "c83b78a614689c38ebee981f9b39a8b377716db85c1fd7dbab604adc02d3313d"
SUBSCRIPTION_SERVER_ID = "7abeebee372f304e050aaaf92be863f4a86490e382f8c79db68fd94040d691b4"
BROWSER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36")

# Balances and monthly usage are fixed-point integers scaled by 1e8 (micro-cents).
USD_SCALE = 100_000_000.0

PERCENT_KEYS = ("usagePercent", "usedPercent", "percentUsed", "percent", "usage_percent", "used_percent",
                "utilization", "utilizationPercent", "utilization_percent", "usage")
RESET_IN_KEYS = ("resetInSec", "resetInSeconds", "resetSeconds", "reset_sec", "reset_in_sec",
                 "resetsInSec", "resetsInSeconds", "resetIn", "resetSec")
RESET_AT_KEYS = ("resetAt", "resetsAt", "reset_at", "resets_at", "nextReset", "next_reset", "renewAt", "renew_at")
ROLLING_KEYS = ("rollingUsage", "rolling", "rolling_usage", "rollingWindow", "rolling_window")
WEEKLY_KEYS = ("weeklyUsage", "weekly", "weekly_usage", "weeklyWindow", "weekly_window")
MONTHLY_KEYS = ("monthlyUsage", "monthly", "monthly_usage", "monthlyWindow", "monthly_window")
CONSOLE_WORKSPACE = re.compile(r"^(?:wrk_|org_)[A-Za-z0-9_-]+$")


class OpenCodeError(Exception):
    """A failed read. kind: auth | api | parse | network | nosub."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message

    def record(self, product: str = "OpenCode") -> dict[str, Any]:
        if self.kind == "auth":
            return unauthenticated(f"{product} session expired; paste a fresh opencode.ai cookie")
        return error(self.message)


# --- cookies and workspaces ----------------------------------------------------


def request_cookie(header: str | None) -> str | None:
    """Only the session cookies are forwarded, as CodexBar's normalizer does."""
    if not header:
        return None
    kept = [f"{name}={value}" for name, value in cookie_pairs(header).items() if name in SESSION_COOKIES and value]
    return "; ".join(kept) or None


def has_cookie(header: str, names: tuple[str, ...]) -> bool:
    return any(name in names and value for name, value in cookie_pairs(header).items())


def normalize_workspace(raw: Any) -> str | None:
    """A wrk_/org_ id, from a raw id or an opencode.ai workspace/console URL."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if CONSOLE_WORKSPACE.match(text):
        return text
    match = re.search(r"opencode\.ai/(?:workspace|console)/((?:wrk_|org_)[A-Za-z0-9_-]+)", text)
    if match:
        return match.group(1)
    match = re.search(r"wrk_[A-Za-z0-9]+", text)
    return match.group(0) if match else None


# --- transport -----------------------------------------------------------------


def looks_signed_out(text: str) -> bool:
    lower = text.lower()
    return any(marker in lower for marker in (
        "login", "sign in", "auth/authorize", "not associated with an account", 'actor of type "public"'))


def server_message(text: str) -> str | None:
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"(?i)<title>([^<]+)</title>", text)
        return match.group(1).strip() if match else None
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            if isinstance(data.get(key), str) and data[key]:
                return data[key]
    return None


def console_get(ctx: Context, cookie: str, url: str, workspace: str | None) -> Any:
    """Console JSON. HTTP 401 is a signed-out session; other failures are API errors."""
    headers = {"Cookie": cookie, "User-Agent": BROWSER_AGENT}
    if workspace:
        headers[WORKSPACE_HEADER] = workspace
    response = ctx.get(url, headers=headers)
    if response.error:
        raise OpenCodeError("network", f"OpenCode request failed: {response.error}")
    if response.status == 401:
        raise OpenCodeError("auth", "signed out")
    if response.status != 200:
        raise OpenCodeError("api", f"OpenCode Console request failed (HTTP {response.status})")
    try:
        return json.loads(response.text)
    except ValueError:
        raise OpenCodeError("parse", "OpenCode Console answered with something other than JSON") from None


def server_url(server_id: str, args: list[Any] | None) -> str:
    query: dict[str, str] = {"id": server_id}
    if args:
        query["args"] = json.dumps(args, separators=(",", ":"))
    return f"{BASE}/_server?{urlencode(query)}"


def server_fn(ctx: Context, cookie: str, server_id: str, args: list[Any] | None, method: str, referer: str) -> str:
    """One SolidStart server function call, as the legacy dashboard makes it."""
    headers = {
        "Cookie": cookie,
        "X-Server-Id": server_id,
        "X-Server-Instance": f"server-fn:{uuid.uuid4()}",
        "User-Agent": BROWSER_AGENT,
        "Origin": BASE,
        "Referer": referer,
        "Accept": "text/javascript, application/json;q=0.9, */*;q=0.8",
    }
    if method == "GET":
        response = ctx.get(server_url(server_id, args), headers=headers)
    else:
        body = json.dumps(args if args is not None else [], separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
        response = ctx.post(f"{BASE}/_server", headers=headers, data=body)
    return legacy_text(response)


def legacy_text(response: Any) -> str:
    if response.error:
        raise OpenCodeError("network", f"OpenCode request failed: {response.error}")
    text = response.text
    if response.status in (401, 403) or looks_signed_out(text):
        raise OpenCodeError("auth", "signed out")
    if response.status != 200:
        message = server_message(text)
        suffix = f": {message}" if message else ""
        raise OpenCodeError("api", f"OpenCode request failed (HTTP {response.status}){suffix}")
    return text


def page_text(ctx: Context, cookie: str, url: str) -> str:
    headers = {"Cookie": cookie, "User-Agent": BROWSER_AGENT,
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    return legacy_text(ctx.get(url, headers=headers))


def with_legacy_fallback(
    cookie: str,
    console: Callable[[], Any],
    legacy: Callable[[], Any],
    *,
    requires_console_cookie: bool = False,
    usable: Callable[[Any], bool] = lambda value: True,
) -> Any:
    """Console first; the legacy path when it fails and a legacy cookie exists.

    A failed legacy read never turns a Console access failure into a sign-in
    error, and "no subscription" is an answer, not a failure to retry.
    """
    if requires_console_cookie and not has_cookie(cookie, CONSOLE_COOKIES):
        return legacy()
    try:
        return console()
    except OpenCodeError as console_error:
        if console_error.kind == "nosub" or not has_cookie(cookie, LEGACY_COOKIES):
            raise
        preserve = console_error.kind != "auth" and has_cookie(cookie, CONSOLE_COOKIES)
        try:
            value = legacy()
        except OpenCodeError:
            if preserve:
                raise console_error from None
            raise
        if not usable(value) and preserve:
            raise console_error from None
        return value


def console_workspace(ctx: Context, cookie: str) -> str:
    rows = console_get(ctx, cookie, CONSOLE_ORGS, None)
    for row in rows if isinstance(rows, list) else []:
        identifier = row.get("id") if isinstance(row, dict) else None
        if isinstance(identifier, str) and CONSOLE_WORKSPACE.match(identifier):
            return identifier
    raise OpenCodeError("parse", "OpenCode listed no Console workspace")


def legacy_workspace_ids(text: str) -> list[str]:
    found = re.findall(r'id\s*:\s*"(wrk_[^"]+)"', text)
    if found:
        return found
    try:
        data = json.loads(text)
    except ValueError:
        return []
    results: list[str] = []

    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
        elif isinstance(value, str) and value.startswith("wrk_") and value not in results:
            results.append(value)

    collect(data)
    return results


def legacy_workspace(ctx: Context, cookie: str) -> str:
    text = server_fn(ctx, cookie, WORKSPACES_SERVER_ID, None, "GET", BASE)
    ids = legacy_workspace_ids(text)
    if not ids:
        ids = legacy_workspace_ids(server_fn(ctx, cookie, WORKSPACES_SERVER_ID, [], "POST", BASE))
    if not ids:
        raise OpenCodeError("parse", "OpenCode listed no workspace")
    return ids[0]


def resolve_workspace(ctx: Context, cookie: str, override: str | None, *, requires_console_cookie: bool) -> str:
    if override:
        return override
    return with_legacy_fallback(
        cookie,
        lambda: console_workspace(ctx, cookie),
        lambda: legacy_workspace(ctx, cookie),
        requires_console_cookie=requires_console_cookie,
    )


# --- quota parsing ---------------------------------------------------------------


def first(mapping: dict[str, Any], keys: tuple[str, ...], convert: Callable[[Any], Any]) -> Any:
    for key in keys:
        value = convert(mapping.get(key))
        if value is not None:
            return value
    return None


def date_value(value: Any) -> str | None:
    """An ISO timestamp; numbers count only when they look like epoch times."""
    number = num(value)
    if number is not None:
        return iso(number) if number > 1_000_000_000 else None
    return iso(value) if isinstance(value, str) else None


def percent(meter: dict[str, Any], *, fraction_or_percent: bool = True, base_fields: bool = False) -> float | None:
    """Used percent from a direct field, or from used / limit.

    Dashboard JSON may report fractions (0..1); the Go API and computed
    used/limit percentages are already 0..100.
    """
    direct = first(meter, PERCENT_KEYS, num)
    value = direct
    if value is None:
        used_keys = ("used", "usage", "consumed", "count", "usedTokens") + (() if base_fields else ("usedMicroCents",))
        limit_keys = ("limit", "total", "quota", "max", "cap", "tokenLimit") + (() if base_fields else ("limitMicroCents",))
        used = first(meter, used_keys, num)
        limit = first(meter, limit_keys, num)
        if used is not None and limit:
            value = used / limit * 100.0
    if value is None:
        return None
    if direct is not None and fraction_or_percent and 0 <= value <= 1.0:
        value *= 100.0
    return max(0.0, min(100.0, float(value)))


def reset_at(meter: dict[str, Any], ctx: Context, *, base_fields: bool = False) -> str | None:
    seconds = first(meter, RESET_IN_KEYS, num)
    if seconds is not None:
        return (ctx.now() + timedelta(seconds=int(seconds))).isoformat()
    for key in RESET_AT_KEYS:
        if meter.get(key) is not None:
            found = date_value(meter.get(key))
            if found or base_fields:
                return found
    return None


def parse_meter(meter: Any, ctx: Context, **options: Any) -> tuple[float, str | None] | None:
    if not isinstance(meter, dict):
        return None
    base_fields = options.pop("base_fields", False)
    used = percent(meter, base_fields=base_fields, **options)
    if used is None:
        return None
    return used, reset_at(meter, ctx, base_fields=base_fields)


def quota_windows(rolling: Any, weekly: Any, monthly: Any) -> list[dict[str, Any] | None]:
    """5h, 7d and Month windows from parsed (percent, reset) pairs."""
    result = [window("rolling", period_label(300), used_percent=rolling[0], reset_at=rolling[1])]
    if weekly is not None:
        result.append(window("weekly", period_label(10080), used_percent=weekly[0], reset_at=weekly[1]))
    if monthly is not None:
        result.append(window("monthly", "Month", used_percent=monthly[0], reset_at=monthly[1]))
    return result


def is_null_status(data: Any) -> bool:
    return data is None or (isinstance(data, dict) and "access" in data and data["access"] is None)


def parse_console_go(data: Any, ctx: Context) -> dict[str, Any] | None:
    """Console micro-cent meters: fiveHour, week, month. A month meter without
    its own reset uses the subscription period end (access.endsAt)."""
    meters = dig_dict(data, "access", "meters")
    if meters is None or not isinstance(meters.get("fiveHour"), dict):
        return None
    rolling = parse_meter(meters["fiveHour"], ctx)
    if rolling is None:
        return None
    weekly = None
    if meters.get("week") is not None:
        weekly = parse_meter(meters.get("week"), ctx)
        if weekly is None:
            return None
    monthly_meter = meters.get("month")
    monthly = None
    if isinstance(monthly_meter, dict):
        monthly_meter = dict(monthly_meter)
        if monthly_meter.get("resetsAt") is None:
            monthly_meter["resetsAt"] = data["access"].get("endsAt")
        monthly = parse_meter(monthly_meter, ctx)
    return {"rolling": rolling, "weekly": weekly, "monthly": monthly}


def dig_dict(value: Any, *path: str) -> dict[str, Any] | None:
    for step in path:
        if not isinstance(value, dict):
            return None
        value = value.get(step)
    return value if isinstance(value, dict) else None


def parse_subscription_json(text: str, ctx: Context, *, requires_weekly: bool) -> dict[str, Any] | None:
    """The legacy dashboard's subscription JSON: rollingUsage/weeklyUsage(/monthlyUsage),
    at the top level or under usage/data/result/billing/payload."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    candidates = [data]
    for key in ("data", "result", "billing", "payload"):
        if isinstance(data.get(key), dict):
            candidates.append(data[key])
    for candidate in candidates:
        found = usage_dictionary(candidate, ctx, requires_weekly=requires_weekly)
        if found:
            return found
    return None


def usage_dictionary(values: dict[str, Any], ctx: Context, *, requires_weekly: bool) -> dict[str, Any] | None:
    if isinstance(values.get("usage"), dict):
        found = usage_dictionary(values["usage"], ctx, requires_weekly=requires_weekly)
        if found:
            return found

    def pick(keys: tuple[str, ...]) -> dict[str, Any] | None:
        return next((values[key] for key in keys if isinstance(values.get(key), dict)), None)

    rolling, weekly = pick(ROLLING_KEYS), pick(WEEKLY_KEYS)
    monthly = None if requires_weekly else pick(MONTHLY_KEYS)
    if rolling is None or (requires_weekly and weekly is None):
        return None
    parsed_rolling = parse_meter(rolling, ctx, base_fields=requires_weekly)
    if parsed_rolling is None:
        return None
    parsed_weekly = parse_meter(weekly, ctx, base_fields=requires_weekly) if weekly is not None else None
    if weekly is not None and parsed_weekly is None:
        return None
    return {"rolling": parsed_rolling, "weekly": parsed_weekly,
            "monthly": parse_meter(monthly, ctx) if monthly is not None else None}


def legacy_percent(name: str, text: str) -> float | None:
    match = re.search(name + r"[^}]*?usagePercent\s*:\s*([0-9]+(?:\.[0-9]+)?)", text)
    return float(match.group(1)) if match else None


def legacy_reset(name: str, text: str, ctx: Context) -> str | None:
    match = re.search(name + r"[^}]*?resetInSec\s*:\s*([0-9]+)", text)
    return (ctx.now() + timedelta(seconds=int(match.group(1)))).isoformat() if match else None


# --- billing ---------------------------------------------------------------------


def console_balance(data: Any) -> float | None:
    """USD from the Console billing status; None for modes without a prepaid balance."""
    if not isinstance(data, dict):
        raise OpenCodeError("parse", "Invalid OpenCode billing payload")
    billing_mode, mode = data.get("billingMode"), data.get("mode")
    if billing_mode not in ("prepaid", "legacy", "seat", "credit") or mode not in ("pay-as-you-go", "invoiceable"):
        raise OpenCodeError("parse", "Invalid OpenCode billing payload")
    if billing_mode != "prepaid" or mode != "pay-as-you-go":
        return None
    raw = data.get("balanceMicroCents")
    if not isinstance(raw, str) or not re.fullmatch(r"-?[0-9]+", raw):
        raise OpenCodeError("parse", "Missing OpenCode balance")
    return int(raw) / USD_SCALE


def payload_number(field: str, text: str) -> float | None:
    """A field from JSON or SolidStart's `$R[...]` payload (`balance:$R[3]=1`)."""
    pattern = r'(?:"' + field + r'"|\b' + field + r')\s*:\s*(?:\$R\[\d+\]\s*=\s*)?(-?[0-9]+(?:\.[0-9]+)?)'
    match = re.search(pattern, text)
    return float(match.group(1)) if match else None


def has_customer(text: str) -> bool:
    return re.search(r'(?:"customerID"|\bcustomerID)\s*:\s*(?:\$R\[\d+\]\s*=\s*)?"[^"]+"', text) is not None


def zen_billing(text: str) -> dict[str, Any] | None:
    """The legacy billing server function: monthlyUsage and balance in micro-cents,
    monthlyLimit in whole USD. customerID must be present before any number counts."""
    if not has_customer(text):
        return None
    usage = payload_number("monthlyUsage", text)
    if usage is None:
        return None
    raw_balance = payload_number("balance", text)
    has_subscription = (re.search(r'(?:"subscription"|\bsubscription)\s*:\s*(?:\$R\[\d+\]\s*=\s*)?[^,}]+', text) is not None
                        and re.search(r'(?:"subscription"|\bsubscription)\s*:\s*(?:\$R\[\d+\]\s*=\s*)?null', text) is None)
    return {
        "usage": usage / USD_SCALE,
        "limit": payload_number("monthlyLimit", text),
        "balance": None if raw_balance is None else raw_balance / USD_SCALE,
        "hasSubscription": has_subscription,
    }


def legacy_billing_text(ctx: Context, cookie: str, workspace: str) -> str:
    return server_fn(ctx, cookie, BILLING_SERVER_ID, [workspace], "GET", f"{BASE}/workspace/{workspace}")


# --- the base provider -------------------------------------------------------------


def console_usage(ctx: Context, cookie: str, workspace: str) -> dict[str, Any]:
    status = console_get(ctx, cookie, CONSOLE_GO_STATUS, workspace)
    quota = parse_console_go(status, ctx)
    if quota:
        return ok(quota_windows(quota["rolling"], quota["weekly"], None))
    if not is_null_status(status):
        raise OpenCodeError("parse", "Invalid OpenCode Console usage payload")
    # A null Go status means no quota. Spend is only published once the
    # workspace is confirmed to be a pay-as-you-go one without Go.
    organization = console_get(ctx, cookie, CONSOLE_ORG_CURRENT, workspace)
    if not isinstance(organization, dict) or organization.get("hasGoSubscription") is not False:
        raise OpenCodeError("parse", "OpenCode Console subscription usage is unavailable")
    billing = console_get(ctx, cookie, CONSOLE_BILLING, workspace)
    if not isinstance(billing, dict) or billing.get("mode") != "pay-as-you-go":
        raise OpenCodeError("parse", "No supported OpenCode pay-as-you-go billing is available")
    summary = console_get(ctx, cookie, f"{CONSOLE_SUMMARY}?range=30d", workspace)
    raw = summary.get("totalCostMicroCents") if isinstance(summary, dict) else None
    if isinstance(raw, str) and not raw.isdigit():
        raw = None
    spent = num(raw)
    if spent is None:
        raise OpenCodeError("parse", "Invalid OpenCode usage summary")
    try:
        balance_usd = console_balance(billing)
    except OpenCodeError:
        balance_usd = None
    return ok(balances=[balance("balance", "Balance", balance_usd, "USD")],
              detail=f"{money(spent / USD_SCALE)} last 30 days")


def legacy_usage(ctx: Context, cookie: str, workspace: str) -> dict[str, Any]:
    try:
        return ok(quota_windows(*legacy_subscription(ctx, cookie, workspace), None))
    except OpenCodeError as subscription_error:
        if subscription_error.kind not in ("api", "parse"):
            raise
        # Pay-as-you-go workspaces have no subscription; their spend is in billing.
        try:
            billing = zen_billing(legacy_billing_text(ctx, cookie, workspace))
        except OpenCodeError as billing_error:
            if billing_error.kind == "auth":
                raise
            billing = None
        if billing is None or billing["hasSubscription"]:
            raise subscription_error from None
        return pay_as_you_go(billing)


def pay_as_you_go(billing: dict[str, Any]) -> dict[str, Any]:
    limit = num(billing["limit"])
    windows = []
    detail = None
    if limit:
        windows.append(window("month", "Month", used=billing["usage"], limit=limit, currency="USD"))
    else:
        detail = f"{money(billing['usage'])} this month"
    return ok(windows, balances=[balance("balance", "Balance", billing["balance"], "USD")], detail=detail)


def legacy_subscription(ctx: Context, cookie: str, workspace: str) -> tuple[Any, Any]:
    referer = f"{BASE}/workspace/{workspace}/billing"
    text = server_fn(ctx, cookie, SUBSCRIPTION_SERVER_ID, [workspace], "GET", referer)
    if is_null_payload(text):
        raise OpenCodeError("api", "OpenCode returned no subscription usage for this workspace")
    if parse_subscription_json(text, ctx, requires_weekly=True) is None and legacy_percent("rollingUsage", text) is None:
        text = server_fn(ctx, cookie, SUBSCRIPTION_SERVER_ID, [workspace], "POST", referer)
        if is_null_payload(text):
            raise OpenCodeError("api", "OpenCode returned no subscription usage for this workspace")
    parsed = parse_subscription_json(text, ctx, requires_weekly=True)
    if parsed:
        return parsed["rolling"], parsed["weekly"]
    rolling = (legacy_percent("rollingUsage", text), legacy_reset("rollingUsage", text, ctx))
    weekly = (legacy_percent("weeklyUsage", text), legacy_reset("weeklyUsage", text, ctx))
    if None in rolling or None in weekly:
        raise OpenCodeError("parse", "OpenCode usage fields are missing")
    return rolling, weekly


def is_null_payload(text: str) -> bool:
    trimmed = text.strip()
    if trimmed.lower() == "null":
        return True
    # A server function resolving to null: `…["server-fn:<uuid>"]=[],null)`.
    return re.search(r"\]\s*=\s*\[\s*\]\s*,\s*null\s*\)\s*$", trimmed) is not None


def fetch(ctx: Context) -> dict[str, Any] | None:
    raw = ctx.cookie(COOKIE_DOMAINS, required=SESSION_COOKIES)
    if not raw:
        return None
    cookie = request_cookie(raw)
    if not cookie:
        return unauthenticated("The opencode.ai cookie has no session; paste a fresh one")
    override_raw = ctx.setting("workspaceId", ("CODEXBAR_OPENCODE_WORKSPACE_ID",))
    override = normalize_workspace(override_raw)
    if override_raw and not override:
        return error("workspaceId is not an OpenCode workspace id or URL")
    try:
        workspace = resolve_workspace(ctx, cookie, override, requires_console_cookie=True)
        return with_legacy_fallback(
            cookie,
            lambda: console_usage(ctx, cookie, workspace),
            lambda: legacy_usage(ctx, cookie, workspace),
            requires_console_cookie=True,
        )
    except OpenCodeError as failure_reason:
        return failure_reason.record()
