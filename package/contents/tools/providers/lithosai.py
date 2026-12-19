# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's lithosai.ts (https://github.com/steipete/CodexBar, MIT).
"""LithosAI: the active organization's prepaid balance and month-to-date spend.

Read from the console's own endpoints with its session: both
`__Host-console_session` and `__Host-console_csrf` are needed, the CSRF value
echoed as X-Console-Csrf. /api/me names the active organization, sent as
X-Organization-Id to /api/billing (balance in nanos, 1 USD = 10^9) and the
optional /api/billing/spend for the current UTC month. Inference API keys
cannot read console billing.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import web_failure
from ._sdk import Context, Response, balance, cookie_pairs, error, money, ok, unauthenticated

SPEC = {
    "id": "lithosai",
    "name": "LithosAI",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.lithosai.cloud",
    "defaultDetail": "Paste a console.lithosai.cloud Cookie header to read the balance",
    "auth": "web",
    "setup": "cookie in providers.json (a console.lithosai.cloud Cookie header with __Host-console_session and __Host-console_csrf), or browser cookies",
    "source": "GET https://console.lithosai.cloud/api/me, /api/billing and /api/billing/spend",
    "values": "Prepaid balance (USD) and spend this month (UTC)",
    "icon": None,
}

ORIGIN = "https://console.lithosai.cloud"
SESSION, CSRF = "__Host-console_session", "__Host-console_csrf"
ORGANIZATION_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_SAFE = 2**53 - 1


class Invalid(Exception):
    pass


def nanos(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) > MAX_SAFE:
        if isinstance(value, float) and value.is_integer() and abs(value) <= MAX_SAFE:
            return int(value)
        raise Invalid("integer amount")
    return value


def month_spend(report: Any, start: str, end: str) -> int:
    if not isinstance(report, dict) or report.get("start") != start or report.get("end") != end:
        raise Invalid("spend range")
    days = report.get("days")
    if not isinstance(days, list):
        raise Invalid("spend range")
    total = 0
    for day in days:
        if not isinstance(day, dict):
            raise Invalid("spend day")
        date = day.get("day")
        if not isinstance(date, str) or not DAY.match(date) or not start <= date <= end:
            raise Invalid("spend day")
        amount = nanos(day.get("nanos"))
        if amount < 0:
            raise Invalid("spend amount")
        total += amount
    return total


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["console.lithosai.cloud"], required=[SESSION, CSRF])
    if not cookie:
        return None
    pairs = cookie_pairs(cookie)
    if not pairs.get(SESSION) or not pairs.get(CSRF):
        return unauthenticated(f"The LithosAI Cookie header needs both {SESSION} and {CSRF}")
    headers = {"Cookie": cookie, "X-Console-Csrf": pairs[CSRF]}

    def get(path: str) -> Response:
        return ctx.get(f"{ORIGIN}{path}", headers=headers)

    me = get("/api/me")
    if me.status != 200 or me.error:
        return web_failure(me, "LithosAI", expired=(401,))
    organization = me.data.get("activeOrganization") if isinstance(me.data, dict) else None
    organization_id = organization.get("id") if isinstance(organization, dict) else None
    if not isinstance(organization_id, str) or not ORGANIZATION_ID.match(organization_id.strip()):
        return error("Could not parse the LithosAI active organization")
    headers["X-Organization-Id"] = organization_id.strip()

    billing = get("/api/billing")
    if billing.status != 200 or billing.error:
        return web_failure(billing, "LithosAI", expired=(401,))
    data = billing.data
    try:
        if not isinstance(data, dict):
            raise Invalid("billing")
        left = nanos(data.get("balanceNanos")) / 1e9
    except Invalid as invalid:
        return error(f"Could not parse LithosAI {invalid}")

    notes = []
    if data.get("onHold") is True:
        notes.append("Account on hold")
    # Spend is optional: a broken report must not discard the balance.
    end = ctx.now().strftime("%Y-%m-%d")
    start = end[:8] + "01"
    spend = get(f"/api/billing/spend?start={start}&end={end}")
    if spend.status == 401:
        return web_failure(spend, "LithosAI", expired=(401,))
    try:
        if spend.status != 200 or spend.error:
            raise Invalid("spend")
        notes.append(f"{money(month_spend(spend.data, start, end) / 1e9)} this month")
    except Invalid:
        notes.append("Spend unavailable")
    return ok(balances=[balance("balance", "Balance", left, "USD")], detail=" · ".join(notes))
