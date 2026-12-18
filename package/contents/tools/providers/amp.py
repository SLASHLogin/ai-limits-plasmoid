# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's AmpUsageParser.swift and AmpUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Amp: Amp Free, the monthly Tier allowances, and credit balances.

Three sources, tried in CodexBar's order:

1. `amp usage` from the signed-in Amp CLI;
2. an Amp access token, POSTed to ampcode.com/api/internal?userDisplayBalanceInfo,
   which answers with the same text the CLI prints;
3. a browser `session` cookie for ampcode.com/settings, whose page embeds the
   Amp Free counters (this one has no Tier or credit data).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ._sdk import Context, balance, dig, error, failure, ok, unauthenticated, window

SPEC = {
    "id": "amp",
    "name": "Amp",
    "shortName": "AM",
    "symbol": "amp-symbolic.svg",
    "url": "https://ampcode.com/settings/usage",
    "defaultDetail": "Sign in to the Amp CLI or add an Amp access token to read usage",
    "auth": "cli",
    "setup": "the signed-in `amp` CLI, or apiKey in providers.json / AMP_API_KEY (an Amp access token), "
             "or an ampcode.com cookie (session)",
    "source": "`amp usage`, POST https://ampcode.com/api/internal?userDisplayBalanceInfo, or the "
              "ampcode.com/settings page",
    "values": "Tier agent dollars and orb hours, Amp Free, individual and workspace credits (USD)",
    "icon": {"from": "Lobe Icons amp.svg", "license": "MIT", "mark": "Amp logo", "owner": "Amp Inc."},
}

API_URL = "https://ampcode.com/api/internal?userDisplayBalanceInfo"
SETTINGS_URL = "https://ampcode.com/settings"

AMOUNT = r"([0-9][0-9,]*(?:\.[0-9]+)?)"
IDENTITY = re.compile(r"(?im)^\s*Signed in as\s+([^\s(]+)(?:\s+\(([^\r\n)]+)\))?\s*$")
FREE_DOLLARS = re.compile(r"(?im)^\s*Amp Free:\s*\$?" + AMOUNT + r"\s*/\s*\$?" + AMOUNT
                          + r"\s+remaining(?:\s*\(replenishes\s*\+\$?" + AMOUNT + r"\s*/\s*hour\))?")
FREE_PERCENT = re.compile(r"(?im)^\s*Amp Free:\s*" + AMOUNT
                          + r"\s*%\s+remaining(?:\s+today)?(?:\s*(\(resets\s+daily\)))?")
_SUBSCRIPTION_TAIL = (r"\s*" + AMOUNT + r"\s*%\s+other\s+usage\s+and\s+" + AMOUNT
                      + r"\s*%\s+orb\s+usage\s+remaining\s*-\s*resets\s+upon\s+renewal\s+in\s+"
                      r"([0-9][0-9,]*)\s+(days?|months?)(?:\s+-\s+https?://\S+)?\s*$")
SUBSCRIPTIONS = (re.compile(r"(?im)^\s*Subscription\s+(.+?):" + _SUBSCRIPTION_TAIL),
                 re.compile(r"(?im)^\s*Amp\s+(.+?)\s+Subscription:" + _SUBSCRIPTION_TAIL))
TIER = re.compile(r"(?im)^\s*Amp\s+([^\r\n]+?)\s+Tier:\s*agent\s+usage\s+\$" + AMOUNT + r"\s+of\s+\$" + AMOUNT
                  + r"\s+remaining\b([^\r\n]*?)resets\s+upon\s+renewal\s+in\s+([0-9][0-9,]*)\s+(days?|months?)\b")
ORB = re.compile(r"(?i)\borb\s+usage\s+" + AMOUNT + r"h\s+of\s+" + AMOUNT
                 + r"h\s+a1\.small\s+orb\s+hours\s+remaining\b")
PERIOD = re.compile(r"\bperiod\s+(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})\b")
INDIVIDUAL = re.compile(r"(?im)^\s*Individual credits:\s*\$?" + AMOUNT + r"\s+remaining")
WORKSPACE = re.compile(r"(?im)^\s*Workspace\s+(.+?):\s*\$?" + AMOUNT + r"\s+remaining")
ENTERPRISE = re.compile(r"(?im)^\s*Workspace\s+(.+?):\s*usage\s+paid\s+by\s+your\s+enterprise\b")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class SignedOut(Exception):
    pass


def amount(text: str | None) -> float | None:
    try:
        return float(text.replace(",", "")) if text else None
    except ValueError:
        return None


def looks_signed_out(text: str) -> bool:
    lower = text.lower()
    return "sign in" in lower or "log in" in lower or "login" in lower


def add_months(moment: datetime, months: int) -> datetime:
    month = moment.month - 1 + months
    year = moment.year + month // 12
    month = month % 12 + 1
    for day in (moment.day, 30, 29, 28):
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    return moment


def renewal(value: str, unit: str, now: datetime) -> datetime | None:
    try:
        count = int(value.replace(",", ""))
    except ValueError:
        return None
    if count > 100_000:
        return None
    return add_months(now, count) if unit.lower().startswith("month") else now + timedelta(days=count)


def next_free_reset(now: datetime) -> datetime | None:
    """Amp Free's daily reset: 8:00 PM America/New_York."""
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001 - no tz database: leave the reset unknown
        return None
    local = now.astimezone(zone)
    candidate = local.replace(hour=20, minute=0, second=0, microsecond=0)
    if candidate <= local:
        candidate = (local + timedelta(days=1)).replace(hour=20, minute=0, second=0, microsecond=0)
    return candidate.astimezone(timezone.utc)


def parse_display(raw: str, now: datetime) -> dict[str, Any]:
    """The record for the CLI's (and the API's) usage text."""
    text = ANSI.sub("", raw).replace("**", "")
    if IDENTITY.search(text) is None and looks_signed_out(text):
        raise SignedOut()

    windows: list[Any] = []
    plan = None
    tier = TIER.search(text)
    subscription = next((match for match in (pattern.search(text) for pattern in SUBSCRIPTIONS) if match), None)
    if tier:
        remaining, limit = amount(tier.group(2)), amount(tier.group(3))
        period = PERIOD.search(tier.group(4))
        reset = None
        if period:
            try:
                start = datetime.strptime(period.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                end = datetime.strptime(period.group(2), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                reset = end if end > start else None
            except ValueError:
                reset = None
        reset = reset or renewal(tier.group(5), tier.group(6), now)
        if remaining is not None and limit and limit > 0 and reset is not None:
            plan = tier.group(1).strip()
            windows.append(window("agent", "Agent", remaining=min(remaining, limit), limit=limit,
                                  reset_at=reset.isoformat(), currency="USD"))
            orb = ORB.search(tier.group(4))
            if orb and amount(orb.group(2)):
                orb_limit = amount(orb.group(2))
                windows.append(window("orb", "Orb", remaining=min(amount(orb.group(1)) or 0, orb_limit),
                                      limit=orb_limit, reset_at=reset.isoformat()))
    elif subscription:
        reset = renewal(subscription.group(4), subscription.group(5), now)
        other, orb_left = amount(subscription.group(2)), amount(subscription.group(3))
        if subscription.group(1).strip() and other is not None and orb_left is not None and reset is not None:
            plan = subscription.group(1).strip()
            windows.append(window("other", "Other", remaining_percent=other, reset_at=reset.isoformat()))
            windows.append(window("orb", "Orb", remaining_percent=orb_left, reset_at=reset.isoformat()))

    free = FREE_DOLLARS.search(text)
    free_percent = FREE_PERCENT.search(text) if not free else None
    if free and amount(free.group(2)) is not None:
        left, quota = amount(free.group(1)) or 0.0, amount(free.group(2)) or 0.0
        hourly = amount(free.group(3)) or 0.0
        used = max(0.0, quota - left)
        reset = now + timedelta(hours=used / hourly) if quota > 0 and hourly > 0 else None
        windows.append(window("free", "Free", used=min(used, quota), limit=quota, currency="USD",
                              reset_at=reset.isoformat() if reset else None))
    elif free_percent:
        reset = next_free_reset(now) if free_percent.group(2) else None
        windows.append(window("free", "Free", remaining_percent=amount(free_percent.group(1)),
                              reset_at=reset.isoformat() if reset else None))

    balances = []
    individual = INDIVIDUAL.search(text)
    if individual:
        balances.append(balance("individual", "Credits", amount(individual.group(1)), "USD"))
    for match in WORKSPACE.finditer(text):
        name = match.group(1).strip()
        if name:
            balances.append(balance(f"workspace-{name}", f"Workspace {name}", amount(match.group(2)), "USD"))
    enterprise = [match.group(1).strip() for match in ENTERPRISE.finditer(text) if match.group(1).strip()]

    if not any(windows) and not any(balances) and not enterprise:
        raise ValueError("no Amp usage in the output")
    if plan is None:
        plan = "Amp Free" if any(windows) else ("Enterprise" if enterprise else None)
    return ok(windows, balances=balances, detail=plan)


def parse_settings_page(html: str, now: datetime) -> dict[str, Any]:
    """Amp Free from the settings page's embedded freeTierUsage object."""
    for key in ("freeTierUsage", "getFreeTierUsage"):
        start = html.find(key)
        brace = html.find("{", start) if start >= 0 else -1
        end = html.find("}", brace) if brace >= 0 else -1
        if end < 0:
            continue
        body = html[brace:end + 1]

        def value(name: str) -> float | None:
            match = re.search(r"\b" + name + r"\b\s*:\s*([0-9]+(?:\.[0-9]+)?)", body)
            return float(match.group(1)) if match else None

        quota, used, hourly = value("quota"), value("used"), value("hourlyReplenishment")
        if quota is None or used is None or hourly is None:
            continue
        reset = now + timedelta(hours=used / hourly) if quota > 0 and hourly > 0 else None
        percent = min(100.0, used / quota * 100) if quota > 0 else 0.0
        return ok([window("free", "Free", used_percent=percent, reset_at=reset.isoformat() if reset else None)],
                  detail="Amp Free")
    if looks_signed_out(html):
        raise SignedOut()
    raise ValueError("no Amp Free usage on the settings page")


def from_cli(ctx: Context) -> dict[str, Any] | None:
    """The CLI's record; an unauthenticated/error record when it ran but did
    not report usage (kept only if no other source is set up); None without it."""
    if not ctx.which("amp"):
        return None
    result = ctx.run(["amp", "usage"], timeout=15, env={**ctx.env, "NO_COLOR": "1"})
    if result is None:
        return None
    output = result.stdout if result.stdout.strip() else result.stderr
    if not output.strip():
        return error("The Amp CLI returned no usage data")
    try:
        return parse_display(output, ctx.now())
    except SignedOut:
        return unauthenticated("The Amp CLI is not signed in; run amp login")
    except ValueError:
        return error("Could not parse `amp usage` output")


def from_api(ctx: Context, token: str) -> dict[str, Any]:
    response = ctx.post(API_URL, bearer=token, json_body={"method": "userDisplayBalanceInfo", "params": {}})
    if response.status in (401, 403):
        return unauthenticated("Amp access token is invalid or expired; create a new one")
    if not response.ok:
        return failure(response, "Amp usage request")
    data = response.data
    if not isinstance(data, dict):
        return error("Could not parse the Amp usage response")
    if data.get("ok") is not True:
        if dig(data, "error", "code") == "auth-required":
            return unauthenticated("Amp access token is invalid or expired; create a new one")
        return error("Amp usage API returned an error")
    text = dig(data, "result", "displayText")
    if not isinstance(text, str) or not text:
        return error("Amp answered without usage text")
    try:
        return parse_display(text, ctx.now())
    except SignedOut:
        return unauthenticated("Amp access token is invalid or expired; create a new one")
    except ValueError:
        return error("Could not parse the Amp usage text")


def from_web(ctx: Context, cookie: str) -> dict[str, Any]:
    response = ctx.get(SETTINGS_URL, headers={
        "Cookie": cookie,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Origin": "https://ampcode.com",
        "Referer": SETTINGS_URL,
    })
    if response.status in (401, 403):
        return unauthenticated("Amp session cookie expired; sign in at ampcode.com again")
    if not response.ok:
        return failure(response, "Amp settings request")
    try:
        return parse_settings_page(response.text, ctx.now())
    except SignedOut:
        return unauthenticated("Amp session cookie expired; sign in at ampcode.com again")
    except ValueError:
        return error("Could not find Amp Free usage on the settings page")


def fetch(ctx: Context) -> dict[str, Any] | None:
    cli = from_cli(ctx)
    if cli is not None and cli.get("state") == "ok":
        return cli
    token = ctx.secret("apiKey", env=("AMP_API_KEY",))
    if token:
        return from_api(ctx, token)
    cookie = ctx.cookie(["ampcode.com"], required=["session"])
    if cookie:
        return from_web(ctx, cookie)
    return cli
