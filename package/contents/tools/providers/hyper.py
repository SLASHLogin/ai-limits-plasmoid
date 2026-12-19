# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's hyper.ts (https://github.com/steipete/CodexBar, MIT).
"""Charm Hyper: the team's Hypercredit balance.

Two sources, as CodexBar has them. A hyper.charm.land browser session reads
the signed-in team dashboard (the landing page redirects there) and takes the
"Hypercredits Available" figure from its markup. An API key reads the
documented GET /v1/credits, which accepts bearer keys only, so cookies are
never sent to it. The session is preferred; a missing, expired, or
unreachable session falls back to the key. `"source": "web"` disables the
key, `"source": "api"` skips the session.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import session_expired
from ._sdk import Context, balance, error, failure, num, ok

SPEC = {
    "id": "hyper",
    "name": "Charm Hyper",
    "shortName": "H",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://hyper.charm.land/",
    "defaultDetail": "Add a Charm Hyper API key or session cookie to read Hypercredits",
    "auth": "api",
    "setup": "apiKey in providers.json, or HYPER_API_KEY; or cookie (a hyper.charm.land Cookie header), or browser cookies",
    "source": "GET https://hyper.charm.land/ (team dashboard, session) or /v1/credits (API key)",
    "values": "Hypercredit balance",
    "icon": None,
}

ORIGIN = "https://hyper.charm.land"
TEAM = re.compile(r"/teams/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DASHBOARD_BALANCE = re.compile(
    r"Hypercredits Available[\s\S]{0,400}?text-5xl font-bold\">\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*<")


def credits(amount: Any) -> dict[str, Any]:
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or num(amount) is None:
        return error("Charm Hyper balance must be a non-negative number")
    return ok(balances=[balance("credits", "Credits", amount, unit="HC")])


def fetch(ctx: Context) -> dict[str, Any] | None:
    source = str(ctx.setting("source", default="auto")).lower()
    key = ctx.secret("apiKey", env=("HYPER_API_KEY",)) if source != "web" else None
    cookie = ctx.cookie(["hyper.charm.land"]) if source != "api" else None
    if not key and not cookie:
        return None

    if cookie:
        page = ctx.get(f"{ORIGIN}/", headers={"Cookie": cookie, "Accept": "text/html"})
        if page.error:
            if not key:
                return error("Charm Hyper session request failed")
        elif page.status in (401, 403) or 300 <= page.status < 400 or (
                page.status == 200 and not TEAM.search(page.url) and not TEAM.search(page.text)):
            # Not the dashboard: the signed-out landing page or a rejected session.
            if not key:
                return session_expired("Charm Hyper")
        elif page.status != 200:
            return failure(page, "Charm Hyper dashboard request")
        else:
            match = DASHBOARD_BALANCE.search(page.text)
            return credits(float(match.group(1).replace(",", "")) if match else None)

    response = ctx.get(f"{ORIGIN}/v1/credits", bearer=key, timeout=10)
    if not response.ok:
        return failure(response, "Charm Hyper credits request")
    data = response.data
    if not isinstance(data, dict):
        return error("Charm Hyper credits response is not valid JSON")
    return credits(data.get("balance"))
