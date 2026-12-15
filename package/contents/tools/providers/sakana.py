# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's sakana.js (https://github.com/steipete/CodexBar, MIT).
"""Sakana AI: the 5-hour and weekly quotas from the console billing page.

There is no JSON API: console.sakana.ai/billing is server-rendered HTML whose
"5-hour" and "Weekly" cards carry "N% used" and "Resets on <date> at <time>"
(UTC). The pay-as-you-go tab adds the prepaid credit balance.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ._web import cookie_header
from ._sdk import Context, balance, error, failure, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "sakana",
    "name": "Sakana AI",
    "shortName": "S",
    "symbol": "sakana-symbolic.svg",
    "url": "https://console.sakana.ai/billing",
    "defaultDetail": "Paste a console.sakana.ai Cookie header to read quotas",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header from console.sakana.ai/billing), or SAKANA_COOKIE",
    "source": "GET https://console.sakana.ai/billing (HTML) and ?tab=payAsYouGo",
    "values": "5-hour and weekly quota (percent), pay-as-you-go credit balance (USD)",
    "icon": {"from": "Lobe Icons sakana.svg", "license": "MIT", "mark": "Sakana AI logo", "owner": "Sakana AI Co., Ltd."},
}

URL = "https://console.sakana.ai/billing"
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
BOUNDARY = re.compile(
    r"""<p[^>]*>\s*(?:5-hour|Weekly)\s*</p>|<div[^>]*data-slot=(?:"card"|'card'|"card-title"|'card-title')[^>]*>""",
    re.IGNORECASE,
)


def capture(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text, re.IGNORECASE)
    value = match.group(1).strip() if match else ""
    return value or None


def reset_date(text: str | None) -> datetime | None:
    match = re.match(r"^(\w+) (\d{1,2}), (\d{4}) at (\d{1,2}):(\d{2}) (AM|PM)$", text or "", re.IGNORECASE)
    if not match or match.group(1).lower() not in MONTHS:
        return None
    hour, minute = int(match.group(4)), int(match.group(5))
    if not 1 <= hour <= 12 or minute > 59:
        return None
    hour = hour % 12 + (12 if match.group(6).upper() == "PM" else 0)
    try:
        return datetime(int(match.group(3)), MONTHS.index(match.group(1).lower()) + 1, int(match.group(2)),
                        hour, minute, tzinfo=timezone.utc)
    except ValueError:
        return None


class ParseError(Exception):
    pass


def quota(html: str, title: str, minutes: int) -> dict[str, Any] | None:
    match = re.search(rf"<p[^>]*>\s*{title}\s*</p>", html, re.IGNORECASE)
    if not match:
        return None
    rest = html[match.end():]
    boundary = BOUNDARY.search(rest)
    body = rest[: boundary.start() if boundary else len(rest)].strip()
    if not body:
        return None
    percent = num(capture(r"<p[^>]*>\s*([0-9]+(?:\.[0-9]+)?)% used\s*</p>", body))
    if percent is None or percent > 100:
        raise ParseError(f"invalid {title} usage percentage")
    reset = reset_date(capture(r"<p[^>]*>\s*Resets on ([^<]+?)\s*</p>", body))
    return window(title.lower(), period_label(minutes), used_percent=percent, reset_at=reset.isoformat() if reset else None)


def same_origin(response: Any) -> bool:
    return not response.url or re.match(r"^https://console\.sakana\.ai(?::443)?/", response.url, re.IGNORECASE) is not None


def payg_balance(ctx: Context, headers: dict[str, str]) -> dict[str, Any] | None:
    response = ctx.get(f"{URL}?tab=payAsYouGo", headers=headers)
    if not response.ok or not same_origin(response):
        return None
    amount = capture(
        r"""<h2[^>]*>\s*Credit balance\s*</h2>[\s\S]{0,900}?<p[^>]*tabular-nums[^"]*"[^>]*>\$?([0-9][0-9,]*(?:\.[0-9]+)?)</p>""",
        response.text,
    )
    return balance("payg", "Credits", amount, "USD") if amount else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = cookie_header(ctx, ["console.sakana.ai"], env=("SAKANA_COOKIE",))
    if not cookie:
        return None
    headers = {"Cookie": cookie, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"}
    response = ctx.get(URL, headers=headers)
    if response.status in (401, 403) or 300 <= response.status < 400 or (response.ok and not same_origin(response)):
        return unauthenticated("Sakana login is required; paste a fresh Cookie header")
    if not response.ok:
        return failure(response, "Sakana billing page")
    html = response.text
    if not html.strip():
        return error("Sakana billing page was empty")
    try:
        windows = [quota(html, "5-hour", 300), quota(html, "Weekly", 10080)]
    except ParseError as problem:
        return error(f"Could not parse the Sakana billing page: {problem}")
    if not any(windows):
        # The console renders its sign-in page in place of billing for a stale session.
        if re.search(r"sign[\s-]?in|log[\s-]?in", html, re.IGNORECASE):
            return unauthenticated("Sakana login is required; paste a fresh Cookie header")
        return error("Sakana billing page has no usage limit windows")
    plan = capture(r'<div[^>]*data-slot="card-title"[^>]*>[\s\S]*?<span>\s*([^<]+?)\s*</span>', html)
    price = capture(r'<div[^>]*data-slot="card-title"[^>]*>[\s\S]*?<span>[^<]+</span>\s*<span[^>]*>\s*([^<]+?)\s*</span>', html)
    detail = " ".join(part for part in (plan, price) if part) or None
    return ok(windows, balances=[payg_balance(ctx, headers)], detail=detail)
