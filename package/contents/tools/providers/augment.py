# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's AuggieCLIProbe.swift and AugmentStatusProbe.swift (https://github.com/steipete/CodexBar, MIT).
"""Augment Code: the billing cycle's credits.

`auggie account status` from the signed-in Auggie CLI comes first, as in
CodexBar; otherwise an app.augmentcode.com browser session reads
/api/credits (and /api/subscription for the plan and cycle end).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ._sdk import Context, error, failure, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "augment",
    "name": "Augment",
    "shortName": "AU",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.augmentcode.com/account/subscription",
    "defaultDetail": "Sign in to the Auggie CLI, or add an app.augmentcode.com cookie, to read usage",
    "auth": "cli",
    "setup": "the signed-in `auggie` CLI (auggie login), or an app.augmentcode.com cookie in providers.json",
    "source": "`auggie account status`, or GET https://app.augmentcode.com/api/credits and /api/subscription",
    "values": "Credits used of the billing cycle's allowance, cycle end, plan",
    "icon": None,
}

BASE = "https://app.augmentcode.com"
SESSION_COOKIES = (
    "session", "_session", "web_rpc_proxy_session", "auth0", "auth0.is.authenticated", "a0.spajs.txs",
    "__Secure-next-auth.session-token", "next-auth.session-token", "__Secure-authjs.session-token",
    "__Host-authjs.csrf-token", "authjs.session-token",
)


def integer(text: str) -> int | None:
    try:
        return int(text.replace(",", ""))
    except ValueError:
        return None


def parse_cli(output: str) -> dict[str, Any] | None:
    """Credits from `auggie account status`, legacy and 2026 layouts."""
    monthly = remaining = used = total = None
    cycle_end = None
    for line in output.splitlines():
        text = line.strip()
        match = re.search(r"([\d,]+)\s+credits\s*/\s*month", text)
        if match:
            monthly = integer(match.group(1))
            total = total if total is not None else monthly
        elif "Max Plan" in text and "credits" in text and "remaining" not in text:
            match = re.search(r"([\d,]+)\s+credits", text)
            if match:
                monthly = integer(match.group(1))
        if "credits remaining" in text and "billing cycle" not in text:
            match = re.search(r"([\d,]+)\s+credits\s+remaining", text)
            if match:
                remaining = integer(match.group(1))
        if "remaining" in text and "credits used" in text:
            match = re.search(r"([\d,]+)\s+remaining", text)
            if match:
                remaining = integer(match.group(1))
            match = re.search(r"([\d,]+)\s*/\s*([\d,]+)\s+credits used", text)
            if match:
                used, total = integer(match.group(1)), integer(match.group(2))
        if "billing cycle" in text and "ends" in text:
            match = re.search(r"ends\s+(\d{1,2})/(\d{1,2})/(\d{4})", text)
            if match:
                try:
                    # A local calendar date; the cycle ends as that day starts.
                    cycle_end = datetime(int(match.group(3)), int(match.group(1)), int(match.group(2))).astimezone()
                except ValueError:
                    cycle_end = None
    limit = total if total is not None else monthly
    if remaining is None or limit is None:
        return None
    if used is None:
        used = max(0, limit - remaining)
    plan = f"{monthly:,} credits/month" if monthly is not None else None
    return ok([window("credits", "Credits", used=min(used, limit), limit=limit,
                      reset_at=cycle_end.astimezone(timezone.utc).isoformat() if cycle_end else None)],
              detail=plan)


def from_cli(ctx: Context) -> dict[str, Any] | None:
    if not ctx.which("auggie"):
        return None
    result = ctx.run(["auggie", "account", "status"], timeout=15)
    if result is None:
        return None
    output = result.stdout
    if not output.strip():
        return error("The Auggie CLI returned no output")
    if "Authentication failed" in output or "auggie login" in output:
        return unauthenticated("The Auggie CLI is not signed in; run auggie login")
    return parse_cli(output) or error("Could not parse `auggie account status` output")


def from_web(ctx: Context, cookie: str) -> dict[str, Any]:
    headers = {"Cookie": cookie}
    response = ctx.get(f"{BASE}/api/credits", headers=headers, timeout=15)
    if response.status in (401, 403):
        return unauthenticated("Augment session expired; sign in at app.augmentcode.com again")
    if not response.ok:
        return failure(response, "Augment credits request")
    credits = response.data
    if not isinstance(credits, dict):
        return error("Could not parse the Augment credits response")
    remaining = num(credits.get("usageUnitsRemaining"))
    consumed = num(credits.get("usageUnitsConsumedThisBillingCycle"))
    limit = num(credits.get("usageUnitsAvailable"))
    if not limit and remaining is not None and consumed is not None:
        limit = remaining + consumed

    plan = cycle_end = None
    subscription = ctx.get(f"{BASE}/api/subscription", headers=headers, timeout=15)
    if subscription.ok and isinstance(subscription.data, dict):
        plan = subscription.data.get("planName") if isinstance(subscription.data.get("planName"), str) else None
        cycle_end = iso(subscription.data.get("billingPeriodEnd"))
    return ok([window("credits", "Credits", used=consumed, remaining=remaining if consumed is None else None,
                      limit=limit, reset_at=cycle_end)], detail=plan)


def fetch(ctx: Context) -> dict[str, Any] | None:
    cli = from_cli(ctx)
    if cli is not None and cli.get("state") == "ok":
        return cli
    cookie = ctx.cookie(["augmentcode.com", "app.augmentcode.com"], required=SESSION_COOKIES)
    if cookie:
        return from_web(ctx, cookie)
    return cli
