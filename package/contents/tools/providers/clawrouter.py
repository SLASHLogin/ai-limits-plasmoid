# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's clawrouter.js (https://github.com/steipete/CodexBar, MIT).
"""ClawRouter: the monthly budget of the policy behind an API key.

/v1/usage reports the policy's budget (in integer microdollars), keyed by a
YYYY-MM window, plus request and cost totals across every routed provider.
"""

from __future__ import annotations

import re
from typing import Any

from ._b3 import usd
from ._sdk import Context, dig, endpoint_url, error, failure, ok, unauthenticated, window

SPEC = {
    "id": "clawrouter",
    "name": "ClawRouter",
    "shortName": "C",
    "symbol": "clawrouter-symbolic.svg",
    "url": "https://clawrouter.openclaw.ai",
    "defaultDetail": "Add a ClawRouter API key to read the monthly budget",
    "auth": "api",
    "setup": "apiKey in providers.json, or CLAWROUTER_API_KEY; optional baseUrl (HTTPS) or CLAWROUTER_BASE_URL",
    "source": "GET https://clawrouter.openclaw.ai/v1/usage",
    "values": "Monthly policy budget (USD) with reset; requests and spend",
    "icon": {"from": "Lobe Icons openclaw.svg", "license": "MIT", "mark": "OpenClaw logo", "owner": "OpenClaw"},
}

DEFAULT_BASE = "https://clawrouter.openclaw.ai"
WINDOW_KEY = re.compile(r"(\d{4})-(\d{2})$")


def micros(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value / 1_000_000


def monthly_reset(window_key: Any) -> str | None:
    match = WINDOW_KEY.search(window_key) if isinstance(window_key, str) else None
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2)) + 1
    if month == 13:
        year, month = year + 1, 1
    return f"{year:04d}-{month:02d}-01T00:00:00+00:00"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("CLAWROUTER_API_KEY",))
    if not token:
        return None
    raw = ctx.setting("baseUrl", ("CLAWROUTER_BASE_URL",), DEFAULT_BASE)
    if isinstance(raw, str) and "://" not in raw:
        raw = f"https://{raw}"
    base = endpoint_url(raw)
    if base is None:
        return error("ClawRouter baseUrl must be an HTTPS URL")
    if not base.endswith("/v1"):
        base += "/v1"

    response = ctx.get(f"{base}/usage", bearer=token)
    if response.status in (401, 403):
        return unauthenticated("ClawRouter rejected the API key; check it and its policy")
    if not response.ok:
        return failure(response, "ClawRouter usage request")
    payload = response.data
    budget = dig(payload, "budget")
    summary = dig(payload, "usage", "summary")
    if not isinstance(budget, dict) or not isinstance(summary, dict):
        return error("ClawRouter answered with an unexpected usage shape")

    limit = micros(budget.get("limitMicros"))
    spent = micros(budget.get("spentMicros"))
    cost = micros(summary.get("actualCostMicros"))
    requests = summary.get("requestCount")
    reset = monthly_reset(budget.get("windowKey"))

    month = None
    if limit is not None and spent is not None and limit > 0:
        month = window("budget", "Month", used=spent, limit=limit, reset_at=reset, currency="USD")
    parts = [] if budget.get("configured") is True else ["Unmetered"]
    if isinstance(requests, int) and not isinstance(requests, bool):
        parts.append(f"{requests:,} requests")
    if month is None and cost is not None:
        parts.append(f"{usd(cost)} this month")
    return ok([month], detail=" · ".join(parts) or None)
