# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's typesafe.ts (https://github.com/steipete/CodexBar, MIT).
"""TypeSafe: the console's credit balance and this billing cycle's spend.

Read from console.typesafe.ai/api/billing/overview with the console session.
The session cookie's name is not assumed, so any typesafe.ai Cookie header is
tried. The endpoint refuses requests that do not look same-origin, and
Cloudflare refuses curl-like User-Agents, so both are sent as a browser would.
An inference API key cannot read billing.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import session_expired, web_failure
from ._sdk import BROWSER_UA, Context, balance, error, money, ok

SPEC = {
    "id": "typesafe",
    "name": "TypeSafe",
    "shortName": "T",
    "symbol": "typesafe-symbolic.svg",
    "url": "https://console.typesafe.ai/billing",
    "defaultDetail": "Paste a console.typesafe.ai Cookie header to read billing",
    "auth": "web",
    "setup": "cookie in providers.json (the Cookie header of the /api/billing/overview request on console.typesafe.ai/billing), or browser cookies",
    "source": "GET https://console.typesafe.ai/api/billing/overview",
    "values": "Credit balance (USD) and spend this billing cycle",
    "icon": {"from": "Lobe Icons typesafeai.svg", "license": "MIT", "mark": "TypeSafe logo", "owner": "TypeSafe AI"},
}

URL = "https://console.typesafe.ai/api/billing/overview"
LOGIN_PAGE = re.compile(r"(?:login|sign[-\s]?in|\(auth\))", re.IGNORECASE)
FAILURE = "TypeSafe billing overview could not be read; check console.typesafe.ai/billing"


def finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except OverflowError:
        return None
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        return None
    return value


def plan_label(plan: Any) -> str | None:
    if not isinstance(plan, str) or not plan.strip():
        return None
    if plan.strip() == "free_plan":
        return "Free"
    return " ".join(part.capitalize() for part in re.split(r"[_-]+", plan.strip()) if part)


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["console.typesafe.ai", "typesafe.ai"])
    if not cookie:
        return None
    response = ctx.get(URL, headers={
        "Cookie": cookie,
        "Origin": "https://console.typesafe.ai",
        "Referer": "https://console.typesafe.ai/billing",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "User-Agent": BROWSER_UA,
    }, timeout=10)
    if response.status == 403 and re.search(r"cross-origin request refused", response.text, re.IGNORECASE):
        return error(FAILURE)
    if not response.ok:
        return web_failure(response, "TypeSafe")
    # A signed-out console answers with its HTML login page (redirects are followed).
    body = response.text.strip()
    if body.startswith("<"):
        return session_expired("TypeSafe") if LOGIN_PAGE.search(body) else error(FAILURE)
    billing = response.data.get("billing") if isinstance(response.data, dict) else None
    if not isinstance(billing, dict):
        return error(FAILURE)
    spent = finite(billing.get("spent"))
    left = finite(billing.get("balance"))
    if spent is None or left is None:
        return error(FAILURE)

    cycle = billing.get("cycleLabel").strip() if isinstance(billing.get("cycleLabel"), str) else ""
    spend = f"{money(spent)} spent ({cycle})" if cycle else f"{money(spent)} spent"
    plan = plan_label(billing.get("plan"))
    return ok(balances=[balance("balance", "Balance", left, "USD")], detail=f"{plan} · {spend}" if plan else spend)
