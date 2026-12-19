# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's chutes.ts (https://github.com/steipete/CodexBar, MIT).
"""Chutes: the rolling four-hour quota and the monthly subscription quota.

GET /users/me/subscription_usage is required. When it lacks either window,
/users/me/quotas and, per listed chute, /users/me/quota_usage/{chute_id}
fill the gap (best effort: only a rejected key there fails the read). Field
names vary between responses, so keys are matched case- and
punctuation-insensitively against several spellings, as CodexBar does.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any
from urllib.parse import quote

from ._sdk import Context, endpoint_setting, error, failure, iso, ok, period_label, split_query, unauthenticated, window

SPEC = {
    "id": "chutes",
    "name": "Chutes",
    "shortName": "C",
    "symbol": "chutes-symbolic.svg",
    "url": "https://chutes.ai",
    "defaultDetail": "Add a Chutes API key to read quotas",
    "auth": "api",
    "setup": "apiKey in providers.json, or CHUTES_API_KEY; optional baseUrl or CHUTES_API_URL (HTTPS)",
    "source": "GET https://api.chutes.ai/users/me/subscription_usage, then /users/me/quotas "
    "and /users/me/quota_usage/{chute_id} when a window is missing",
    "values": "Rolling 4h quota and monthly subscription quota (or pay-as-you-go chute quotas)",
    "icon": {"from": "Lobe Icons chutes.svg", "license": "MIT", "mark": "Chutes logo", "owner": "Chutes"},
}

DEFAULT_BASE = "https://api.chutes.ai"

ROLLING_PAYLOAD = ("rolling", "rollingwindow", "rolling4h", "fourhour", "fourhourusage", "window4h")
MONTHLY_PAYLOAD = ("monthly", "monthlyusage", "subscription", "subscriptionusage", "billingperiod")
CONTAINERS = ("quotas", "quota", "quotausage", "limits", "usage", "entries", "subscriptionusage")
LABEL = ("label", "name", "title", "type", "quotatype", "period", "window", "windowname", "chuteid")
LIMIT = (
    "limit", "cap", "max", "maximum", "quota", "quotalimit", "monthlycap", "monthlylimit", "requestlimit",
    "tokenlimit", "hardlimit", "total",
)
USED = (
    "used", "usage", "usedamount", "consumed", "consumedamount", "current", "currentusage", "requests",
    "requestcount", "tokens", "tokenusage", "monthlyusage",
)
REMAINING = ("remaining", "available", "balance", "left", "remainingamount", "availableamount")
PERCENT_USED = ("percentused", "usagepercent", "usedpercent", "utilization", "utilizationpercent")
PERCENT_REMAINING = ("percentremaining", "remainingpercent")
RESET = (
    "resetat", "resetsat", "resettime", "nextresetat", "renewsat", "renewalat", "periodend", "currentperiodend",
    "expiresat", "windowend", "endtime",
)
UNIT = ("unit", "units", "currency", "quotaunit")
ACTIVE = ("active", "isactive", "subscriptionactive", "hassubscription")
STATUS = ("status", "state", "subscriptionstatus")
PLAN = ("planname", "plan", "tier", "subscriptionplan", "subscriptiontier")
DURATIONS = (
    (("windowminutes", "periodminutes", "durationminutes"), 1),
    (("windowhours", "periodhours", "durationhours"), 60),
    (("windowdays", "perioddays", "durationdays"), 1440),
    (("windowseconds", "periodseconds", "durationseconds"), 1 / 60),
)
DURATION_TEXT = ("window", "period", "interval", "duration")
DURATION_PATTERN = re.compile(r"^(\+?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(.+)$")


class Rejected(Exception):
    pass


def obj(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def lookup(payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        for candidate in payload:
            if re.sub(r"[^a-z0-9]", "", str(candidate).lower()) == key:
                return payload[candidate]
    return None


def number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = re.sub(r"[,$%]", "", value.strip())
        if not value:
            return None
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def string(value: Any) -> str | None:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (str, int, float)):
        return str(value).strip() or None
    return None


def date(value: Any) -> str | None:
    numeric = number(value) if not isinstance(value, str) or value.strip() else None
    if numeric is not None:
        if numeric <= 0:
            return None
        # Past 1e10 a timestamp is in milliseconds.
        return iso(numeric / 1000 if numeric > 1e10 else numeric)
    return iso(value) if isinstance(value, str) else None


def minutes(payload: dict[str, Any]) -> int | None:
    value = None
    for keys, factor in DURATIONS:
        found = number(lookup(payload, keys))
        if found is not None:
            value = found * factor
            break
    if value is None:
        text = string(lookup(payload, DURATION_TEXT))
        match = DURATION_PATTERN.match(text.lower().replace(" ", "")) if text else None
        if match and float(match.group(1)) > 0:
            unit = match.group(2)
            factor = (
                1 if re.match(r"^(min|m$)", unit) else
                60 if re.match(r"^(hour|hr|h$)", unit) else
                1440 if re.match(r"^(day|d$)", unit) else
                43200 if re.match(r"^(month|mo$)", unit) else None
            )
            value = float(match.group(1)) * factor if factor else None
    if value is None or not math.isfinite(value):
        return None
    rounded = round(value)
    return rounded if rounded > 0 else None


def quota(payload: dict[str, Any], label: str | None = None, default_minutes: int | None = None) -> dict[str, Any] | None:
    limit = number(lookup(payload, LIMIT))
    used = number(lookup(payload, USED))
    remaining = number(lookup(payload, REMAINING))
    percent_used = number(lookup(payload, PERCENT_USED))
    percent_remaining = number(lookup(payload, PERCENT_REMAINING))

    def normalize(value: float) -> float:
        return max(0.0, min(100.0, value * 100 if abs(value) < 1 else value))

    total = limit if limit is not None else (used + remaining if used is not None and remaining is not None else None)
    consumed = used if used is not None else (total - remaining if total is not None and remaining is not None else None)
    if percent_used is not None:
        percent = normalize(percent_used)
    elif percent_remaining is not None:
        percent = 100 - normalize(percent_remaining)
    elif total is not None and total > 0 and consumed is not None:
        percent = consumed / total * 100
    else:
        return None
    described = used if used is not None else (
        max(0.0, limit - remaining) if limit is not None and remaining is not None else None)
    return {
        "label": string(lookup(payload, LABEL)) or label,
        "unit": string(lookup(payload, UNIT)) or "credits",
        "percent": max(0.0, min(100.0, percent)),
        "explicit": percent_used is not None or percent_remaining is not None,
        "used": described,
        "limit": limit,
        "minutes": minutes(payload) or default_minutes,
        "reset": date(lookup(payload, RESET)),
        "key": json.dumps(payload, sort_keys=True, default=str) + "|" + str(label),
    }


def kind(item: dict[str, Any]) -> str | None:
    text = f"{item['label'] or ''} {item['unit']}".lower()
    if re.search(r"rolling|4h|4 h|4-hour|four hour|four-hour", text) or item["minutes"] == 240:
        return "rolling"
    if re.search(r"month|billing|subscription", text) or (item["minutes"] or 0) >= 40320:
        return "monthly"
    return None


def to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "active"):
            return True
        if text in ("false", "0", "no", "inactive", "none"):
            return False
    return None


def parse(value: Any) -> dict[str, Any]:
    root = obj(value) or ({"quotas": value} if isinstance(value, list) else {})
    data = obj(lookup(root, ("data", "result"))) or root

    def dictionary(keys: tuple[str, ...]) -> dict[str, Any] | None:
        return obj(lookup(root, keys)) or obj(lookup(data, keys))

    subscription = dictionary(("subscription", "subscriptionusage", "currentsubscription", "plan")) or {}

    def context(keys: tuple[str, ...], convert: Any) -> Any:
        for source in (root, data, subscription):
            converted = convert(lookup(source, keys))
            if converted is not None:
                return converted
        return None

    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def collect(candidate: Any) -> None:
        if isinstance(candidate, list):
            for item in candidate:
                collect(item)
            return
        if not isinstance(candidate, dict):
            return
        item = quota(candidate)
        if item and item["key"] not in seen:
            seen.add(item["key"])
            found.append(item)
        for child in candidate.values():
            collect(child)

    for candidate in (lookup(root, CONTAINERS), lookup(data, CONTAINERS), data, root):
        collect(candidate)

    rolling_payload = dictionary(ROLLING_PAYLOAD)
    monthly_payload = dictionary(MONTHLY_PAYLOAD)
    rolling = (quota(rolling_payload, "4-hour quota", 240) if rolling_payload else None) or next(
        (item for item in found if kind(item) == "rolling"), None)
    monthly = (quota(monthly_payload, "Monthly quota", 43200) if monthly_payload else None) or next(
        (item for item in found if kind(item) == "monthly"), None)

    active = context(ACTIVE, to_bool)
    if active is None:
        status = (context(STATUS, string) or "").lower()
        if "active" in status and "inactive" not in status:
            active = True
        elif re.search(r"free|inactive|cancel|none|expired", status):
            active = False
    picked = {item["key"] for item in (rolling, monthly) if item}
    return {
        "rolling": rolling,
        "monthly": monthly,
        "fallback": [item for item in found if item["key"] not in picked],
        "plan": context(PLAN, string),
        "active": active,
    }


def pick(parsed: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The two windows CodexBar shows: rolling first, monthly second, and
    otherwise the first unclassified quotas."""
    rolling, monthly, fallback = parsed["rolling"], parsed["monthly"], parsed["fallback"]
    primary = rolling or (fallback[0] if not monthly and fallback else None)
    if monthly:
        secondary = monthly
    elif rolling:
        secondary = fallback[0] if fallback else None
    else:
        secondary = fallback[1] if primary and len(fallback) > 1 else None
    return primary, secondary


def as_window(item: dict[str, Any], slot: str) -> dict[str, Any] | None:
    if slot == "rolling":
        label = period_label(item["minutes"] or 240)
    elif slot == "monthly":
        label = "Month"
    else:
        label = period_label(item["minutes"]) if item["minutes"] else "Quota"
    if not item["explicit"] and item["limit"] and item["used"] is not None:
        return window(slot, label, used=item["used"], limit=item["limit"], reset_at=item["reset"])
    return window(slot, label, used_percent=item["percent"], reset_at=item["reset"])


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("CHUTES_API_KEY",))
    if not token:
        return None
    configured = endpoint_setting(ctx, "baseUrl", ("CHUTES_API_URL",), DEFAULT_BASE, bare_host=True, query=True)
    if configured is None:
        return error("Chutes baseUrl must use HTTPS")
    base, rest = split_query(configured)

    def get(path: str) -> Any:
        response = ctx.get(f"{base}/users/me/{path}{rest}", bearer=token, timeout=15)
        if response.status in (401, 403):
            raise Rejected
        if not response.ok:
            return response
        data = response.data
        return data if isinstance(data, (dict, list)) else response

    try:
        first = get("subscription_usage")
        if not isinstance(first, (dict, list)):
            if first.ok:
                return error("Chutes answered with invalid JSON")
            return failure(first, "Chutes usage request")
        parsed = parse(first)
        if not parsed["rolling"] or not parsed["monthly"]:
            extra = quotas(get)
            if extra and any(pick(extra)):
                parsed["rolling"] = parsed["rolling"] or extra["rolling"]
                parsed["monthly"] = parsed["monthly"] or extra["monthly"]
                parsed["fallback"].extend(extra["fallback"])
    except Rejected:
        return unauthenticated("Chutes rejected the API key; update it in providers.json")

    primary, secondary = pick(parsed)
    windows = []
    for item in (primary, secondary):
        if item is None:
            continue
        slot = "rolling" if item is parsed["rolling"] else "monthly" if item is parsed["monthly"] else "quota"
        if slot == "quota" and windows:
            slot = "quota-2"
        windows.append(as_window(item, slot))
    detail = parsed["plan"]
    if not detail and parsed["active"] is False:
        detail = "No active subscription"
    if not windows:
        return ok([], detail=detail or "No usage data")
    return ok(windows, detail=detail)


def quotas(get: Any) -> dict[str, Any] | None:
    """The quota list, each chute's definition merged with its usage."""
    raw = get("quotas")
    if not isinstance(raw, (dict, list)):
        return None
    root = obj(raw)
    listing = next((candidate for candidate in (
        raw,
        root.get("quotas") if root else None,
        root.get("data") if root else None,
        obj(root.get("data")).get("quotas") if root and obj(root.get("data")) else None,
    ) if isinstance(candidate, list)), None)
    parsed = parse(raw)
    if listing and any(obj(item) for item in listing):
        enriched = []
        for item in listing:
            definition = obj(item)
            if definition is None:
                continue
            chute = next((s for s in (string(definition.get(k)) for k in ("chute_id", "chuteId", "id")) if s), None)
            usage: dict[str, Any] = {}
            if chute and chute not in (".", "..") and "/" not in chute and "\\" not in chute:
                result = get(f"quota_usage/{quote(chute, safe='')}")
                result = obj(result) if isinstance(result, (dict, list)) else None
                if result:
                    usage = obj(result.get("data")) or obj(result.get("result")) or result
            enriched.append({**definition, **usage})
        merged = parse({"quotas": enriched})
        if any(pick(merged)):
            parsed = merged
    return parsed
