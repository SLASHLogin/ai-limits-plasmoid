# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's notion.ts (https://github.com/steipete/CodexBar, MIT).
"""Notion AI: the member's AI credit allowances for one workspace.

Notion's internal, cookie-authenticated /api/v3 (token_v2): getSpaces picks
the workspace (workspaceId, else the first Business/Enterprise one), then
getCreditRateLimitStatus gives either the personal Standard / Select
billing-period allowances or the legacy rolling and monthly windows.
getAIUsageEligibilityV2 adds the workspace's Notion Credits balance.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from ._web import credentials, curl_headers, is_bare, is_curl, pasted
from ._sdk import BROWSER_UA, Context, balance, dig, error, failure, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "notion",
    "name": "Notion AI",
    "shortName": "N",
    "symbol": "notion-symbolic.svg",
    "url": "https://www.notion.so/settings/ai",
    "defaultDetail": "Sign in to Notion to read AI credits",
    "auth": "web",
    "setup": "cookie in providers.json (token_v2 value, Cookie header, or cURL capture), "
             "optional workspaceId, or browser cookies",
    "source": "POST https://app.notion.com/api/v3/getSpaces and /getCreditRateLimitStatus",
    "values": "Standard and Select monthly AI credits (or rolling and monthly windows), Notion Credits balance",
    "icon": {"from": "Lobe Icons notion.svg", "license": "MIT", "mark": "Notion logo", "owner": "Notion Labs, Inc."},
}

API = "https://app.notion.com/api/v3"
DOMAINS = ["app.notion.com", "www.notion.com", "notion.com", "www.notion.so", "notion.so"]
# Browser headers a pasted cURL capture may contribute, as CodexBar allows.
FORWARDED = (
    "accept", "accept-language", "notion-audit-log-platform", "notion-client-version", "referer",
    "sec-fetch-dest", "sec-fetch-mode", "sec-fetch-site", "user-agent", "x-notion-active-user-header",
)
UNIT_MINUTES = {"m": 1, "h": 60, "d": 1440, "w": 10080}


class Rejected(Exception):
    pass


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


def normalize_id(value: str) -> str:
    return value.strip().replace("-", "").lower()


def unwrap(value: Any) -> dict[str, Any] | None:
    outer = value if isinstance(value, dict) else None
    inner = outer.get("value") if outer and isinstance(outer.get("value"), dict) else None
    innermost = inner.get("value") if inner and isinstance(inner.get("value"), dict) else None
    return innermost or inner or outer


def pick_workspace(spaces: Any, preferred: str) -> dict[str, Any] | None:
    if not isinstance(spaces, dict):
        return None
    ids = [key for key in spaces if (unwrap(dig(spaces[key], "notion_user", key)) or {}).get("id") == key]
    user = ids[0] if len(ids) == 1 else (next(iter(spaces)) if not ids and len(spaces) == 1 else None)
    if user is None or not isinstance(spaces[user], dict):
        return None
    records = spaces[user].get("space") if isinstance(spaces[user].get("space"), dict) else {}
    workspaces = []
    for key in sorted(records):
        record = unwrap(records[key])
        if record:
            workspaces.append({**record, "id": record.get("id") if isinstance(record.get("id"), str) else key})
    if preferred:
        for space in workspaces:
            if normalize_id(space["id"]) == preferred:
                return space
    for space in workspaces:
        if str(space.get("subscription_tier", "")).lower() in ("business", "enterprise"):
            return space
    return workspaces[0] if workspaces else None


def personal(raw: Any, bucket: str, label: str) -> dict[str, Any] | None:
    if not isinstance(raw, list):
        return None
    matches = [entry for entry in raw if isinstance(entry, dict)
               and entry.get("bucketId") == bucket and entry.get("cadence") == "billing_period"]
    entry = matches[0] if len(matches) == 1 else None
    if not entry or entry.get("state") != "resolved":
        return None
    used, limit = num(entry.get("used")), num(entry.get("limit"))
    if used is None or limit is None or limit <= 0:
        return None
    reset = num(entry.get("periodEndMs")) or None
    credit_used, credit_limit = num(dig(entry, "credits", "used")), num(dig(entry, "credits", "limit"))
    if credit_used is not None and credit_limit is not None and credit_limit > 0:
        # The credit counts are more precise than the percentage-scale fields.
        return window(bucket, label, used=credit_used, limit=credit_limit, reset_at=reset)
    return window(bucket, label, used_percent=used / limit * 100, reset_at=reset)


def legacy(usage: dict[str, Any], now: Any) -> list[Any]:
    windows = []
    rolling = usage.get("window")
    if isinstance(rolling, dict):
        used, limit = num(rolling.get("used")), num(rolling.get("limit"))
        token = str(rolling.get("window") or "").strip().lower()
        match = re.fullmatch(r"([1-9][0-9]*)([mhdw])", token)
        label = period_label(int(match.group(1)) * UNIT_MINUTES[match.group(2)]) if match else "Rolling"
        resets = num(usage.get("resetsInSeconds"))
        reset = None
        if resets is not None:
            try:
                reset = (now + timedelta(seconds=resets)).isoformat()
            except OverflowError:
                reset = None
        windows.append(window("rolling", label, used=used, limit=limit, reset_at=reset))
    monthly = usage.get("billingPeriodWindow")
    if isinstance(monthly, dict):
        windows.append(window("monthly", "Month", used=num(monthly.get("used")), limit=num(monthly.get("limit")),
                              reset_at=num(monthly.get("periodEndMs")) or None))
    return windows


def cookie_for(raw: str) -> str:
    return f"token_v2={raw.strip()}" if is_bare(raw) else raw


def fetch(ctx: Context) -> dict[str, Any] | None:
    found = credentials(ctx, DOMAINS, ["token_v2"], token_key="tokenV2")
    if not found:
        return None
    headers = {
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://app.notion.com/",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "User-Agent": BROWSER_UA,
    }
    raw = pasted(ctx)
    if raw and is_curl(raw):
        for name, value in curl_headers(raw).items():
            if name in FORWARDED:
                headers["-".join(part.capitalize() for part in name.split("-"))] = value
    headers["Origin"] = "https://app.notion.com"

    def post(endpoint: str, body: dict[str, Any], timeout: float = 8) -> dict[str, Any]:
        response = ctx.post(f"{API}/{endpoint}", json_body=body, headers=headers, timeout=timeout)
        if response.status == 401:
            raise Rejected()
        if not response.ok:
            raise Failed(failure(response, f"Notion {endpoint} request"))
        if not isinstance(response.data, dict):
            raise Failed(error(f"Notion {endpoint} answered without an object"))
        return response.data

    usage = workspace = None
    for raw_credential in found:
        headers["Cookie"] = cookie_for(raw_credential)
        try:
            workspace = pick_workspace(post("getSpaces", {}), normalize_id(str(ctx.setting("workspaceId") or "")))
            if not workspace:
                return error("No Notion workspace found for this account")
            usage = post("getCreditRateLimitStatus", {"spaceId": workspace["id"]})
            break
        except Rejected:
            continue
        except Failed as problem:
            return problem.record
    if usage is None or workspace is None:
        return unauthenticated("Notion session expired; sign in again or paste a fresh token_v2")

    windows = [personal(usage.get("allowances"), "auto", "Standard"), personal(usage.get("allowances"), "flex", "Select")]
    if not any(windows):
        windows = legacy(usage, ctx.now())
        if str(usage.get("status", "")).lower() == "not_applicable" and not any(windows):
            return error("Notion AI allowances apply to Business and Enterprise workspaces only")
        if usage.get("window") is None and usage.get("billingPeriodWindow") is None:
            return error("Notion returned no AI usage windows")

    balances = []
    eligibility = ctx.post(f"{API}/getAIUsageEligibilityV2", json_body={"spaceId": workspace["id"]},
                           headers=headers, timeout=3)
    if eligibility.ok:
        amount = num(dig(eligibility.data, "premiumCredits", "totalCreditBalance"), allow_negative=True)
        balances.append(balance("credits", "Credits", amount, unit="credits"))
    tier = str(workspace.get("subscription_tier") or "").strip()
    return ok(windows, balances=balances, detail=tier[:1].upper() + tier[1:] if tier else None)
