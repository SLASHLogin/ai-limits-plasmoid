# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's CommandCodeUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Command Code: 5-hour and weekly limits plus the monthly USD credit grant.

An API key (user_...) reads the CLI's /alpha/billing routes; the web session
reads /internal/billing. /billing/credits carries the rolling limits and the
credits left; /billing/subscriptions names the plan and the period end, and
sizes the grant when the credits answer omits monthlyCreditsGranted.
"""

from __future__ import annotations

from typing import Any

from ._web import credentials, epoch, is_bare
from ._sdk import (
    BROWSER_UA,
    Context,
    balance,
    error,
    failure,
    find_cookie,
    num,
    ok,
    period_label,
    unauthenticated,
    window,
)

SPEC = {
    "id": "commandcode",
    "name": "Command Code",
    "shortName": "C",
    "symbol": "commandcode-symbolic.svg",
    "url": "https://commandcode.ai/settings/billing",
    "defaultDetail": "Add a Command Code API key or sign in to commandcode.ai",
    "auth": "web",
    "setup": "apiKey in providers.json or COMMAND_CODE_API_KEY; or cookie (Cookie header, cURL capture, "
             "or the session-token value) or browser cookies. source: \"web\" prefers the cookie",
    "source": "GET https://api.commandcode.ai/alpha/billing/credits (API key) or /internal/billing/credits (session), "
              "plus /billing/subscriptions",
    "values": "5-hour and weekly limits (percent), monthly credits (USD), purchased credits",
    "icon": {"from": "Lobe Icons commandcode.svg", "license": "MIT", "mark": "Command Code logo", "owner": "Command Code"},
}

API = "https://api.commandcode.ai"
WEB = "https://commandcode.ai"
SESSION_COOKIES = (
    "__Secure-commandcode_prod_.session_token",
    "commandcode_prod_.session_token",
    "__Host-commandcode_prod_.session_token",
    "__Host-better-auth.session_token",
    "__Secure-better-auth.session_token",
    "better-auth.session_token",
)
# Monthly USD allowance for subscriptions whose credits answer omits the grant.
PLANS = {
    "individual-go": ("Go", 10),
    "individual-go-v1": ("Go", 10),
    "individual-goat": ("GOAT", 70),
    "individual-pro": ("Pro", 30),
    "individual-pro-v1": ("Pro", 80),
    "individual-max": ("Max", 150),
    "individual-ultra": ("Ultra", 300),
}


def session_cookie(raw: str) -> str | None:
    """A full header keeps its other cookies; a bare token takes the production name."""
    if is_bare(raw):
        return f"{SESSION_COOKIES[0]}={raw.strip()}"
    return raw if find_cookie(raw, SESSION_COOKIES) else None


def rolling(value: Any, minutes: int) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    cap = num(value.get("cap"))
    if cap is None or cap <= 0:
        return None
    used = num(value.get("used"))
    if used is None:
        return None
    return window(period_label(minutes), period_label(minutes), used_percent=used / cap * 100,
                  reset_at=epoch(num(value.get("resetAt")) or value.get("resetAt")))


def subscription(data: Any) -> dict[str, Any] | None:
    """The active subscription, {} for the free tier, None when unknown."""
    if not isinstance(data, dict) or data.get("success") is not True or "data" not in data:
        return None
    if data["data"] is None:
        return {}
    plan = data["data"] if isinstance(data["data"], dict) else {}
    return plan if isinstance(plan.get("planId"), str) and plan["planId"] else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("COMMAND_CODE_API_KEY",))
    cookies = [cookie for cookie in (session_cookie(raw) for raw in credentials(
        ctx, ["commandcode.ai", "www.commandcode.ai"], SESSION_COOKIES, token_env=())) if cookie]
    prefer_web = str(ctx.config.get("source", "auto")).lower() == "web"
    if key and not (prefer_web and cookies):
        prefix, auth = "/alpha", {"bearer": key, "headers": {"Accept": "application/json"}}
    elif cookies:
        prefix, auth = "/internal", {"headers": {
            "Cookie": cookies[0],
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": BROWSER_UA,
            "Origin": WEB,
            "Referer": f"{WEB}/",
        }}
    else:
        return None

    response = ctx.get(f"{API}{prefix}/billing/credits", **auth)
    if response.status in (401, 403):
        return unauthenticated("Command Code rejected the API key" if prefix == "/alpha"
                               else "Command Code session expired; sign in again or paste a fresh cookie")
    if not response.ok:
        return failure(response, "Command Code credits request")
    root = response.data if isinstance(response.data, dict) else {}
    credits = root.get("credits")
    if not isinstance(credits, dict) or num(credits.get("monthlyCredits"), allow_negative=True) is None:
        return error("Command Code answered without monthly credits")
    remaining = num(credits.get("monthlyCredits"), allow_negative=True)
    limits = root.get("windowLimits") if isinstance(root.get("windowLimits"), dict) else credits.get("windowLimits")
    limits = limits if isinstance(limits, dict) else {}

    plan_name = period_end = None
    total = num(credits.get("monthlyCreditsGranted"))
    sub_response = ctx.get(f"{API}{prefix}/billing/subscriptions", **auth)
    sub = subscription(sub_response.data) if sub_response.ok else None
    if sub:
        known = PLANS.get(sub["planId"].lower())
        plan_name = known[0] if known else sub["planId"]
        if not total and known:
            total = known[1]
        end = sub.get("currentPeriodEnd")
        period_end = epoch(num(end)) if num(end) is not None else end

    monthly = None
    balances = []
    if total and total > 0:
        used = max(0, min(total, total - remaining))
        monthly = window("monthly", "Month", used=used, limit=total, reset_at=period_end, currency="USD")
    elif remaining > 0:
        balances.append(balance("monthly", "Month", remaining, "USD"))
    purchased = num(credits.get("purchasedCredits")) or 0
    if purchased > 0:
        balances.append(balance("purchased", "Credits", purchased, "USD"))
    windows = [rolling(limits.get("fiveHour"), 300), rolling(limits.get("weekly"), 10080), monthly]
    return ok(windows, balances=balances, detail=plan_name)
