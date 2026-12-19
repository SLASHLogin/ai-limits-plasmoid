# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's DevinUsageFetcher.swift and DevinUsageSnapshot.swift (https://github.com/steipete/CodexBar, MIT).
"""Devin: the organization's included daily and weekly quotas.

GET app.devin.ai/api/<org>/billing/quota/usage with the browser session's
bearer token. CodexBar imports that token from Chromium localStorage or the
Devin desktop app on macOS only; on Linux it uses the manual setup, as here:
the Authorization value and x-cog-org-id of a successful quota request,
copied from the browser's developer tools.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from ._sdk import Context, balance, error, failure, iso, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "devin",
    "name": "Devin",
    "shortName": "D",
    "symbol": "devin-symbolic.svg",
    "url": "https://app.devin.ai",
    "defaultDetail": "Add a Devin bearer token and organization to read usage",
    "auth": "web",
    "setup": "bearerToken + organization in providers.json (the Authorization and x-cog-org-id of a "
             "billing/quota/usage request), or DEVIN_BEARER_TOKEN / DEVIN_AUTHORIZATION and "
             "DEVIN_ORGANIZATION / DEVIN_ORG",
    "source": "GET https://app.devin.ai/api/<organization>/billing/quota/usage",
    "values": "Daily and weekly quota (percent used), extra usage balance (USD), plan",
    "icon": {"from": "Lobe Icons devin.svg", "license": "MIT", "mark": "Devin logo", "owner": "Cognition AI, Inc."},
}

BASE = "https://app.devin.ai/api/"
MISSING_ORG = "No organizations found for auth1 user"


def bearer(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    token = raw.strip()
    if token.lower().startswith("authorization:"):
        token = token[len("authorization:"):].strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token or None


ORG_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def normalized_organization(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    value = raw.strip()
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return None
    if "://" in value:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        if host != "devin.ai" and not host.endswith(".devin.ai"):
            return None
        pieces = [piece for piece in parts.path.split("/") if piece]
        if len(pieces) < 2 or pieces[0] not in ("org", "organizations"):
            return None
        prefix, slug = pieces[0], pieces[1]
    else:
        value = value.strip("/")
        if value.startswith(("org/", "organizations/")):
            prefix, _, slug = value.partition("/")
        elif value.startswith(("org-", "org_")):
            prefix, slug = "organizations", value
        else:
            prefix, slug = "org", value
    if not slug or slug in (".", "..") or not ORG_SEGMENT.fullmatch(slug):
        return None
    return f"{prefix}/{slug}"


def candidate_paths(organization: str) -> list[str]:
    internal = organization[len("organizations/"):] if organization.startswith("organizations/") else None
    paths = []
    if internal:
        paths.append(f"{internal}/billing/quota/usage")
    paths.append(f"{organization}/billing/quota/usage")
    if organization.startswith("org/"):
        paths.append(f"{organization[4:]}/billing/quota/usage")
    if internal:
        paths.append(f"organizations/{internal}/billing/quota/usage")
    return list(dict.fromkeys(paths))


# --- parsing ----------------------------------------------------------------


def percent_value(value: Any) -> float | None:
    number = num(value)
    if number is None:
        return None
    return float(number) * 100 if number <= 1 else float(number)


def walk(value: Any):
    """Every dict in the payload, depth-first, the outermost first."""
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def nested_percent(value: Any) -> float | None:
    if not isinstance(value, dict):
        return percent_value(value)
    for key in ("used_percent", "usedPercent", "usage_percent", "usagePercent", "percent_used", "percentUsed",
                "percent"):
        if percent_value(value.get(key)) is not None:
            return percent_value(value.get(key))
    for key in ("remaining_percent", "remainingPercent", "percent_remaining", "percentRemaining"):
        if percent_value(value.get(key)) is not None:
            return 100 - percent_value(value.get(key))
    limit = next((num(value.get(key)) for key in ("limit", "quota", "total", "max", "available")
                  if num(value.get(key)) is not None), None)
    if not limit:
        return None
    used = next((num(value.get(key)) for key in ("used", "usage", "used_count", "usedCount", "consumed")
                 if num(value.get(key)) is not None), None)
    if used is not None:
        return used / limit * 100
    left = next((num(value.get(key)) for key in ("remaining", "left", "available")
                 if num(value.get(key)) is not None), None)
    return None if left is None else (limit - left) / limit * 100


def found_window(value: Any) -> tuple[float, str | None] | None:
    percent = nested_percent(value)
    if percent is not None:
        reset = None
        if isinstance(value, dict):
            reset = next((iso(item) for key, item in value.items() if "reset" in key.lower() and iso(item)), None)
        return percent, reset
    if isinstance(value, dict):
        for item in value.values():
            result = found_window(item)
            if result:
                return result
    return None


def search_window(payload: Any, matches) -> tuple[float, str | None] | None:
    for item in walk(payload):
        for key, value in item.items():
            if matches(key.lower()):
                result = found_window(value)
                if result:
                    return result
    return None


def quota(payload: dict[str, Any], prefix: str, matches) -> tuple[float, str | None] | None:
    used = percent_value(payload.get(f"{prefix}_percentage"))
    if used is not None:
        return used, iso(payload.get(f"{prefix}_reset_at"))
    return search_window(payload, matches)


def plan_name(payload: Any) -> str | None:
    for item in walk(payload):
        for key in ("plan_name", "planName", "plan", "tier", "subscription_tier", "subscriptionTier"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                words = value.strip().replace("-", "_").split("_")
                return " ".join(word[:1].upper() + word[1:] for word in words if word)
    return None


def parse(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    daily = None
    if payload.get("hide_daily_quota") is not True:
        daily = quota(payload, "daily", lambda key: "hide" not in key and ("daily" in key or "day" in key))
    weekly = quota(payload, "weekly", lambda key: "hide" not in key and "week" in key)
    if daily is None and weekly is None:
        return None
    windows = []
    if daily:
        windows.append(window("daily", period_label(1440), used_percent=daily[0], reset_at=daily[1]))
    if weekly:
        windows.append(window("weekly", period_label(10080), used_percent=weekly[0], reset_at=weekly[1]))
    extra = num(payload.get("overage_balance"))
    if extra is None and num(payload.get("overage_balance_cents")) is not None:
        extra = num(payload.get("overage_balance_cents")) / 100
    return ok(windows, balances=[balance("extra", "Extra", extra, "USD") if extra is not None else None],
              detail=plan_name(payload))


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = bearer(ctx.secret("bearerToken", env=("DEVIN_BEARER_TOKEN", "DEVIN_AUTHORIZATION")))
    if not token:
        return None
    organization = normalized_organization(ctx.setting("organization", ("DEVIN_ORGANIZATION", "DEVIN_ORG")))
    if organization is None:
        return error("Set organization to the org-... ID from a Devin quota request's x-cog-org-id header")
    headers = {"Accept-Language": "en-US,en;q=0.9"}
    if organization.startswith("organizations/"):
        headers["x-cog-org-id"] = organization[len("organizations/"):]

    last = None
    for path in candidate_paths(organization):
        response = ctx.get(BASE + path, bearer=token, headers=headers, timeout=15)
        if response.status in (401, 403):
            detail = response.data.get("detail") if isinstance(response.data, dict) else None
            if detail == MISSING_ORG:
                return error("Devin found no organization; set organization to the x-cog-org-id value")
            return unauthenticated("Devin rejected the session token; sign in again and copy a new one")
        if not response.ok:
            last = response
            continue
        record = parse(response.data)
        return record if record is not None else error("Could not parse Devin quota usage")
    return failure(last, "Devin quota request")
