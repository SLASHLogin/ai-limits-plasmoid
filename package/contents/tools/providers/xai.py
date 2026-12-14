# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's xai.js (https://github.com/steipete/CodexBar, MIT).
"""xAI developer platform: a team's prepaid credit and its 30-day spend.

Read through xAI's Management API with a management key and the team ID.
The prepaid ledger is inverted and in cents ("-1000" is $10.00 of credit),
and only posts spend at billing-cycle close, so the invoice preview's
unposted charges give a live estimate alongside it. Separate from Grok,
which tracks the consumer subscription.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from ._b4a import usd
from ._sdk import Context, balance, dig, error, failure, num, ok, unauthenticated

SPEC = {
    "id": "xai",
    "name": "xAI",
    "shortName": "X",
    "symbol": "xai-symbolic.svg",
    "url": "https://console.x.ai",
    "defaultDetail": "Add an xAI management key and team ID",
    "auth": "api",
    "setup": "apiKey (a Management API key) and teamId in providers.json, or XAI_MANAGEMENT_API_KEY and XAI_TEAM_ID",
    "source": "GET https://management-api.x.ai/v1/billing/teams/<team>/prepaid/balance, "
              "/postpaid/invoice/preview, and POST /usage",
    "values": "Prepaid credit (posted and live estimate, USD) and 30-day spend",
    "icon": {"from": "Lobe Icons xai.svg", "license": "MIT", "mark": "xAI logo", "owner": "X.AI Corp."},
}

BASE = "https://management-api.x.ai/v1/billing/teams"
CENTS = re.compile(r"^-?\d+(\.\d+)?$")
SIGNED_CENTS = re.compile(r"^-?\d+$")
REJECTED = "xAI rejected the key; use a Management API key, not an inference key"


def signed_cents(value: Any) -> int | None:
    if not isinstance(value, str) or not SIGNED_CENTS.match(value):
        return None
    return int(value)


def live_remaining(ctx: Context, root: str, key: str, posted: float) -> float | None:
    """The posted balance less the current cycle's unposted charges, if reported."""
    response = ctx.get(f"{root}/postpaid/invoice/preview", bearer=key, timeout=5)
    if not response.ok:
        return None
    invoice = dig(response.data, "coreInvoice")
    due = signed_cents(dig(invoice, "amountAfterVat"))
    raw_used = dig(invoice, "prepaidCreditsUsed")
    prepaid_used = 0 if raw_used is None else signed_cents(dig(raw_used, "val"))
    if due is None or prepaid_used is None:
        return None
    return posted - (due - prepaid_used) / 100


def thirty_day_spend(ctx: Context, root: str, key: str) -> float | dict[str, Any] | None:
    """The summed daily USD spend; a record if the key is rejected; None if unavailable."""
    now = ctx.now()
    start = (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
    stamp = lambda moment: moment.strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    body = {
        "analyticsRequest": {
            "timeRange": {"startTime": stamp(start), "endTime": stamp(now), "timezone": "Etc/GMT"},
            "timeUnit": "TIME_UNIT_DAY",
            "values": [{"name": "usd", "aggregation": "AGGREGATION_SUM"}],
            "groupBy": [],
            "filters": [],
        }
    }
    response = ctx.post(f"{root}/usage", bearer=key, json_body=body)
    if response.status in (401, 403) and not response.error:
        return unauthenticated(REJECTED)
    if not response.ok:
        return None
    series = dig(response.data, "timeSeries")
    if not isinstance(series, list):
        return None
    total = 0.0
    for item in series:
        points = dig(item, "dataPoints")
        if not isinstance(points, list):
            return None
        for point in points:
            value = num(dig(point, "values", 0))
            if value is None:
                return None
            total += value
    return total


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("XAI_MANAGEMENT_API_KEY",))
    if not key:
        return None
    team = str(ctx.setting("teamId", ("XAI_TEAM_ID",), "")).strip()
    if not team or "/" in team or team in (".", ".."):
        return error("Set the xAI teamId in providers.json or XAI_TEAM_ID")
    root = f"{BASE}/{quote(team, safe='')}"

    response = ctx.get(f"{root}/prepaid/balance", bearer=key)
    if response.status in (401, 403) and not response.error:
        return unauthenticated(REJECTED)
    if response.status == 404 and not response.error:
        return error("xAI does not know this team; check the team ID and that the key belongs to it")
    if not response.ok:
        return failure(response, "xAI balance request")
    raw = dig(response.data, "total", "val")
    if not isinstance(raw, str) or not CENTS.match(raw.strip()):
        return error("xAI answered without a prepaid balance")
    posted = -float(raw.strip()) / 100

    live = live_remaining(ctx, root, key, posted)
    spend = thirty_day_spend(ctx, root, key)
    if isinstance(spend, dict):
        return spend
    detail = f"{usd(spend)} last 30 days" if spend is not None else None
    return ok(
        balances=[
            balance("prepaid", "Prepaid", posted, "USD"),
            balance("live", "Live (est.)", live, "USD") if live is not None else None,
        ],
        detail=detail,
    )
