# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's aixy.ts (https://github.com/steipete/CodexBar, MIT).
"""Aixy: the budgets that apply to a project API key, and its 7-day spend.

/v1/usage answers the calling key with every applicable key, user, team,
project and organization budget. Hard budgets count settled spend plus
outstanding reservations; monitor budgets count recorded spend. Overlapping
budgets are listed side by side, never summed.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, dig, endpoint_url, error, failure, money, num, ok, strip_v1, window

SPEC = {
    "id": "aixy",
    "name": "Aixy",
    "shortName": "A",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://aixy-gateway.com",
    "defaultDetail": "Add an Aixy API key to read budgets",
    "auth": "api",
    "setup": "apiKey in providers.json, or AIXY_API_KEY; optional baseUrl or AIXY_BASE_URL for a self-hosted gateway",
    "source": "GET https://api.aixy-gateway.com/v1/usage",
    "values": "Applicable key/user/team/project/org budgets (USD) with reset; 7-day key spend",
    "icon": None,
}

DEFAULT_BASE = "https://api.aixy-gateway.com"
SCOPES = {"organization": "Org", "project": "Project", "team": "Team", "user": "User", "api_key": "Key"}
INTERVALS = {"daily": "1d", "weekly": "7d", "monthly": "Month", "lifetime": "Total"}


def applies_to_key(budget: dict[str, Any], key: dict[str, Any]) -> bool:
    targets = budget.get("applies_to")
    return isinstance(targets, list) and bool(targets) and all(
        dig(item, "api_key_id") == key.get("id") and dig(item, "project_id") == key.get("project_id") for item in targets)


def budget_entry(budget: Any, key: dict[str, Any]) -> tuple[tuple[Any, ...], dict[str, Any]] | None:
    if not isinstance(budget, dict) or not applies_to_key(budget, key):
        return None
    raw_scope, raw_interval = budget.get("scope"), budget.get("interval")
    scope = SCOPES.get(raw_scope) if isinstance(raw_scope, str) else None
    interval = INTERVALS.get(raw_interval) if isinstance(raw_interval, str) else None
    limit = num(budget.get("limit_usd"))
    if not scope or not interval or limit is None or limit <= 0:
        return None
    hard = budget.get("enforcement") == "hard"
    if hard:
        availability = budget.get("availability") if isinstance(budget.get("availability"), dict) else {}
        if availability.get("status") != "available":
            return None
        spent, reserved = num(availability.get("spent_usd")), num(availability.get("reserved_usd"))
        try:
            used = None if spent is None or reserved is None else float(spent) + float(reserved)
        except OverflowError:
            return None
    else:
        used = num(budget.get("spend_usd")) if budget.get("spend_status") == "available" else None
    if used is None:
        return None  # an unavailable balance has no number to show
    item = window(f"budget-{budget.get('id')}", f"{scope} {interval}", used=used, limit=limit,
                  reset_at=budget.get("resets_at"), currency="USD")
    if item is None:
        return None
    try:
        sort_ratio = -used / limit
    except OverflowError:
        sort_ratio = float("-inf")
    return (not hard, sort_ratio, str(budget.get("id"))), item


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("AIXY_API_KEY",))
    if not token:
        return None
    base = endpoint_url(ctx.setting("baseUrl", ("AIXY_BASE_URL",), DEFAULT_BASE), http="private")
    if base is None:
        return error("Aixy baseUrl must be HTTPS (HTTP only on a private network)")

    response = ctx.get(f"{strip_v1(base)}/v1/usage", bearer=token)
    if response.status == 404:
        return error("This Aixy gateway has no usage endpoint; update it or check baseUrl")
    if not response.ok:
        return failure(response, "Aixy usage request")
    root = response.data
    if dig(root, "object") != "key.usage" or dig(root, "currency") != "USD" or not isinstance(dig(root, "key"), dict):
        return error("Aixy answered with an unsupported usage format")

    raw_budgets = root.get("budgets")
    if raw_budgets is not None and not isinstance(raw_budgets, list):
        return error("Aixy answered with an unsupported usage format")
    entries = [entry for entry in (budget_entry(item, root["key"]) for item in raw_budgets or []) if entry]
    windows = [item for _, item in sorted(entries, key=lambda entry: entry[0])]
    raw_spend = num(dig(root, "usage", "spend_usd")) if dig(root, "usage", "window") == "7d" else None
    try:
        spend = float(raw_spend) if raw_spend is not None else None
    except OverflowError:
        spend = None
    detail = f"{money(spend)} last 7 days" if spend is not None else None
    return ok(windows, detail=detail)
