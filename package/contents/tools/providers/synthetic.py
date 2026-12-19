# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's synthetic.js (https://github.com/steipete/CodexBar, MIT).
"""Synthetic: the weekly plan quota, search per hour, and legacy lanes.

GET /v2/quotas answers with named lanes: planWeeklyLimit (current plans,
percentage points), or the older rollingFiveHourLimit and weeklyTokenLimit,
plus search.hourly; at the root or under "data". Responses without those
lanes fall back to a generic list of quota objects whose field names vary,
which is why the parser tries several spellings for each figure.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, dig, error, failure, iso, money, num, ok, period_label, window

SPEC = {
    "id": "synthetic",
    "name": "Synthetic",
    "shortName": "S",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://synthetic.new",
    "defaultDetail": "Add a Synthetic API key to read quotas",
    "auth": "api",
    "setup": "apiKey in providers.json, or SYNTHETIC_API_KEY",
    "source": "GET https://api.synthetic.new/v2/quotas",
    "values": "Weekly plan quota (or legacy 5h and weekly lanes) and hourly search quota",
    "icon": None,
}

URL = "https://api.synthetic.new/v2/quotas"

LABEL_KEYS = ("name", "label", "type", "period", "scope", "title", "id")
PERCENT_USED_KEYS = ("percentUsed", "usedPercent", "usagePercent", "usage_percent", "used_percent", "percent_used", "percent")
PERCENT_REMAINING_KEYS = ("percentRemaining", "remainingPercent", "remaining_percent", "percent_remaining")
LIMIT_KEYS = (
    "limit", "messageLimit", "message_limit", "messages", "maxRequests", "max_requests", "requestLimit",
    "request_limit", "quota", "max", "total", "capacity", "allowance",
)
USED_KEYS = (
    "used", "usage", "usedMessages", "used_messages", "messagesUsed", "messages_used", "requests",
    "requestCount", "request_count", "consumed", "spent",
)
REMAINING_KEYS = ("remaining", "left", "available", "balance")
RESET_KEYS = (
    "resetAt", "reset_at", "resetsAt", "resets_at", "renewAt", "renew_at", "renewsAt", "renews_at",
    "nextTickAt", "next_tick_at", "nextRegenAt", "next_regen_at", "periodEnd", "period_end",
    "expiresAt", "expires_at", "endAt", "end_at",
)
PLAN_KEYS = ("plan", "planName", "plan_name", "subscription", "subscriptionPlan", "tier", "package", "packageName")
UNITS = {
    "m": 1, "min": 1, "mins": 1, "minute": 1, "minutes": 1,
    "h": 60, "hr": 60, "hrs": 60, "hour": 60, "hours": 60,
    "d": 1440, "day": 1440, "days": 1440,
}


def number(value: Any) -> float | int | None:
    return num(value, allow_negative=True) if isinstance(value, (int, float, str)) else None


def first_number(payload: dict[str, Any], keys: tuple[str, ...]) -> float | int | None:
    for key in keys:
        value = number(payload.get(key))
        if value is not None:
            return value
    return None


def first_string(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def first_date(payload: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        numeric = number(value)
        if numeric is not None:
            # Plain small numbers are not timestamps.
            if numeric > 1e9:
                return iso(numeric)
            continue
        if isinstance(value, str) and iso(value):
            return iso(value)
    return None


def credits(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str):
            value = value.replace("$", "")
        value = number(value)
        if value is not None:
            return float(value)
    return None


def window_minutes(payload: dict[str, Any]) -> int | None:
    for keys, factor in (
        (("windowMinutes", "window_minutes", "periodMinutes", "period_minutes"), 1),
        (("windowHours", "window_hours", "periodHours", "period_hours"), 60),
        (("windowDays", "window_days", "periodDays", "period_days"), 1440),
        (("windowSeconds", "window_seconds", "periodSeconds", "period_seconds"), 1 / 60),
    ):
        value = first_number(payload, keys)
        if value is not None:
            product = value * factor
            if value > 0 and math.isfinite(product):
                rounded = round(product)
                return rounded if rounded > 0 else None
            return None
    text = first_string(payload, ("window", "windowLabel", "window_label", "period", "periodLabel", "period_label"))
    if text is None:
        return None
    text = "".join(text.lower().split())
    for index, character in enumerate(text):
        if not (character.isdigit() or character == "."):
            break
    else:
        return None
    unit = UNITS.get(text[index:])
    try:
        value = float(text[:index])
    except ValueError:
        return None
    if not unit or not math.isfinite(value) or value <= 0:
        return None
    product = value * unit
    if not math.isfinite(product):
        return None
    rounded = round(product)
    return rounded if rounded > 0 else None


def is_quota(payload: Any) -> bool:
    return isinstance(payload, dict) and any(
        first_number(payload, keys) is not None
        for keys in (LIMIT_KEYS, USED_KEYS, REMAINING_KEYS, PERCENT_USED_KEYS, PERCENT_REMAINING_KEYS)
    )


def parse_quota(payload: dict[str, Any], percentage_points: bool = False) -> dict[str, Any] | None:
    """One lane: its used percentage, window, reset, and any credit amounts.

    Percent fields may be fractions (0.75) or points (75); planWeeklyLimit is
    always points, even below 1% remaining.
    """
    def normalize(value: Any) -> Any:
        if value is None or percentage_points:
            return value
        return value * 100 if value <= 1 else value

    used_percent = normalize(first_number(payload, PERCENT_USED_KEYS))
    remaining_percent = normalize(first_number(payload, PERCENT_REMAINING_KEYS))
    if used_percent is None and remaining_percent is not None:
        used_percent = 100 - remaining_percent
    if used_percent is None:
        limit = first_number(payload, LIMIT_KEYS)
        used = first_number(payload, USED_KEYS)
        remaining = first_number(payload, REMAINING_KEYS)
        if limit is None and used is not None and remaining is not None:
            limit = used + remaining
        if used is None and limit is not None and remaining is not None:
            used = limit - remaining
        if limit is not None and used is not None and limit > 0:
            used_percent = used / limit * 100
    if used_percent is None:
        return None
    quota = {
        "label": first_string(payload, LABEL_KEYS),
        "used_percent": max(0.0, min(100.0, float(used_percent))),
        "minutes": window_minutes(payload),
        "reset": first_date(payload, RESET_KEYS),
        "cost": None,
    }
    cost_limit = credits(payload, ("maxCredits", "max_credits"))
    if cost_limit is not None:
        used_credits = credits(payload, ("usedCredits", "used_credits"))
        if used_credits is None:
            left = credits(payload, ("remainingCredits", "remaining_credits"))
            used_credits = max(0.0, cost_limit - left) if left is not None else cost_limit * quota["used_percent"] / 100
        quota["cost"] = (used_credits, cost_limit)
    return quota


def collect(candidate: Any) -> list[dict[str, Any]]:
    if isinstance(candidate, list):
        return [quota for item in candidate for quota in collect(item)]
    if not isinstance(candidate, dict):
        return []
    if is_quota(candidate):
        return [candidate]
    return [quota for key in sorted(candidate) for quota in collect(candidate[key])]


def named(root: dict[str, Any], data: dict[str, Any] | None, *path: str) -> dict[str, Any] | None:
    for source in (root, data):
        candidate = dig(source, *path) if source is not None else None
        if is_quota(candidate):
            return candidate
    return None


def parse(payload: Any) -> dict[str, Any]:
    root = {"quotas": payload} if isinstance(payload, list) else payload
    if not isinstance(root, dict):
        return error("Synthetic answered with unrecognised quota data")
    data = root.get("data") if isinstance(root.get("data"), dict) else None

    plan_weekly = named(root, data, "planWeeklyLimit")
    # Current plans only enforce the weekly credits; the five-hour lane is retired.
    rolling = None if plan_weekly else named(root, data, "rollingFiveHourLimit")
    weekly = plan_weekly or named(root, data, "weeklyTokenLimit")
    search = named(root, data, "search", "hourly")

    windows = []
    quotas = []
    if rolling or weekly or search:
        for slot, lane, default_minutes, label in (
            ("rolling", rolling, 300, None),
            ("weekly", weekly, 10080, None),
            ("search", search, 60, "Search 1h"),
        ):
            quota = parse_quota(lane, lane is plan_weekly) if lane else None
            if quota is None:
                continue
            quotas.append(quota)
            name = label or period_label(quota["minutes"] or default_minutes)
            windows.append(window(slot, name, used_percent=quota["used_percent"], reset_at=quota["reset"]))
    else:
        values: list[dict[str, Any]] = []
        for candidate in (
            root.get("quotas"), root.get("quota"), root.get("limits"), root.get("usage"), root.get("entries"),
            root.get("subscription"), data,
        ):
            values = collect(candidate)
            if values:
                break
        for index, value in enumerate(values):
            quota = parse_quota(value)
            if quota is None:
                continue
            quotas.append(quota)
            name = period_label(quota["minutes"]) if quota["minutes"] else (quota["label"] or f"Quota {index + 1}")
            windows.append(window(f"quota-{index}", name, used_percent=quota["used_percent"], reset_at=quota["reset"]))
    if not windows:
        return error("Synthetic answered without quota data")

    parts = []
    plan = first_string(root, PLAN_KEYS) or (first_string(data, PLAN_KEYS) if data else None)
    if plan:
        parts.append(plan)
    cost = next((quota["cost"] for quota in quotas if quota["cost"]), None)
    if cost:
        parts.append(f"{money(cost[0])} of {money(cost[1])} credits")
    return ok(windows, detail=" · ".join(parts) or None)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("SYNTHETIC_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if not response.ok:
        return failure(response, "Synthetic quota request")
    return parse(response.data)
