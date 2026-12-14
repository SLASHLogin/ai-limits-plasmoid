# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's t3chat.js (https://github.com/steipete/CodexBar, MIT).
"""T3 Chat: the 4-hour base window and the monthly overage, from the web session.

One tRPC call, getCustomerData, answers JSON lines; the customer record is
nested somewhere inside one of them. Vercel may challenge a bare Cookie
header, so a full cURL capture from the browser is accepted too and its
browser headers (from a fixed allowlist) are forwarded.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from ._c1 import BROWSER_AGENT, cookie_header, cookie_source, curl_headers, epoch, find_object, is_curl, pasted
from ._sdk import Context, error, failure, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "t3chat",
    "name": "T3 Chat",
    "shortName": "T",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://t3.chat/settings/customization",
    "defaultDetail": "Sign in to t3.chat to read usage",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header or a cURL capture of getCustomerData), or browser cookies",
    "source": "GET https://t3.chat/api/trpc/getCustomerData",
    "values": "4-hour base usage and monthly overage (percent)",
    "icon": None,
}

URL = "https://t3.chat/api/trpc/getCustomerData"
INPUT = json.dumps({"0": {"json": {"sessionId": None}, "meta": {"values": {"sessionId": ["undefined"]}}}}, separators=(",", ":"))
FORWARDED = {
    "accept": "Accept",
    "accept-language": "Accept-Language",
    "cache-control": "Cache-Control",
    "pragma": "Pragma",
    "priority": "Priority",
    "referer": "Referer",
    "sec-fetch-dest": "Sec-Fetch-Dest",
    "sec-fetch-mode": "Sec-Fetch-Mode",
    "sec-fetch-site": "Sec-Fetch-Site",
    "trpc-accept": "trpc-accept",
    "user-agent": "User-Agent",
    "x-client-context": "x-client-context",
    "x-deployment-id": "X-Deployment-Id",
    "x-trpc-batch": "x-trpc-batch",
    "x-trpc-source": "x-trpc-source",
}


def is_customer(value: dict[str, Any]) -> bool:
    return ("usageFourHourPercentage" in value or "usageMonthPercentage" in value
            or ("subscription" in value and "usageBand" in value))


def customer_data(body: str) -> dict[str, Any] | None:
    for line in body.splitlines():
        try:
            found = find_object(json.loads(line), is_customer)
        except ValueError:
            continue
        if found is not None:
            return found
    return None


def plan_name(data: dict[str, Any]) -> str | None:
    subscription = data.get("subscription") if isinstance(data.get("subscription"), dict) else {}
    raw = subscription.get("productName") or data.get("subTier")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return " ".join(part[:1].upper() + part[1:] for part in raw.strip().split("-") if part)


def fetch(ctx: Context) -> dict[str, Any] | None:
    if cookie_source(ctx) == "off":
        return None
    cookie = cookie_header(ctx, ["t3.chat"])
    if not cookie:
        return None
    headers = {
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent": BROWSER_AGENT,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "Referer": "https://t3.chat/settings/customization",
        "trpc-accept": "application/jsonl",
        "x-trpc-source": "web-client",
        "x-trpc-batch": "true",
    }
    raw = pasted(ctx)
    if raw and is_curl(raw):
        for name, value in curl_headers(raw).items():
            if name in FORWARDED:
                headers[FORWARDED[name]] = value
    headers["Cookie"] = cookie
    headers["Origin"] = "https://t3.chat"

    response = ctx.get(f"{URL}?batch=1&input={quote(INPUT, safe='')}", headers=headers)
    if response.status in (401, 403):
        return unauthenticated("T3 Chat session expired; sign in again or paste a fresh cookie")
    if response.status == 429 and (response.header("x-vercel-mitigated") or "") == "challenge":
        return error("T3 Chat returned a Vercel challenge; paste the full cURL request, not just the Cookie")
    if not response.ok:
        return failure(response, "T3 Chat usage request")
    data = customer_data(response.text)
    if data is None:
        return error("T3 Chat answered without customer data")

    subscription = data.get("subscription") if isinstance(data.get("subscription"), dict) else {}
    four_hour = num(data.get("usageFourHourPercentage"))
    month = num(data.get("usageMonthPercentage"))
    if month is None:
        month = num(data.get("usagePeriodPercentage"))
    base_reset = epoch(data.get("usageFourHourNextResetAt")) or epoch(data.get("usageWindowNextResetAt"))
    windows = []
    if four_hour is not None:
        windows.append(window("base", period_label(240), used_percent=four_hour, reset_at=base_reset))
    if month is not None:
        windows.append(window("overage", "Overage", used_percent=month,
                              reset_at=epoch(subscription.get("currentPeriodEnd"))))
    return ok(windows, detail=plan_name(data))
