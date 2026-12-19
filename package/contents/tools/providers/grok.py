# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Grok provider (https://github.com/steipete/CodexBar, MIT).
"""Grok: the SuperGrok credit pool used by xAI's Grok Build CLI.

`grok login` caches an OIDC bearer in ~/.grok/auth.json. With it, the CLI's
own billing proxy answers /v1/billing?format=credits: the share of the
credit pool used this period, the period bounds, and any prepaid wallet.
When no bearer works, `grok usage --json` (the CLI renews its own login)
reports the same percentage.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from ._sdk import Context, balance, dig, error, failure, iso, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "grok",
    "name": "Grok",
    "shortName": "X",
    "symbol": "grok-symbolic.svg",
    "url": "https://grok.com/?_s=usage",
    "defaultDetail": "Run `grok login` to read SuperGrok usage",
    "auth": "oauth",
    "setup": "`grok login` (~/.grok/auth.json, or $GROK_HOME/auth.json); or token in providers.json, or GROK_OAUTH_TOKEN",
    "source": "GET https://cli-chat-proxy.grok.com/v1/billing?format=credits and /v1/settings; `grok usage --json` fallback",
    "values": "SuperGrok credit usage (weekly or monthly) with reset, prepaid balance (USD), plan",
    "icon": {"from": "Lobe Icons grok.svg", "license": "MIT", "mark": "Grok logo", "owner": "xAI Corp."},
}

PROXY = "https://cli-chat-proxy.grok.com/v1"
OIDC_SCOPE_PREFIX = "https://auth.x.ai::"
PLAN_NAMES = {"supergrokheavy": "SuperGrok Heavy", "heavy": "SuperGrok Heavy", "supergrok": "SuperGrok"}


def _plan(raw: Any) -> str | None:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        return None
    return PLAN_NAMES.get("".join(c for c in text.lower() if c.isalpha()), text)


def _date(value: Any) -> datetime | None:
    stamp = iso(value) if isinstance(value, str) else None
    return datetime.fromisoformat(stamp) if stamp else None


def normalized_token(raw: Any) -> str | None:
    """A pasted bearer; cookie headers and xai- management keys are refused."""
    token = raw.strip() if isinstance(raw, str) else ""
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    lowered = token.lower()
    if not token or lowered.startswith(("cookie:", "xai-")) or "=" in token:
        return None
    return token


def auth_entry(ctx: Context) -> dict[str, Any] | None:
    """The preferred auth.json entry: SuperGrok OIDC, then the legacy session."""
    home = ctx.env.get("GROK_HOME", "").strip()
    path = ctx.path(home).joinpath("auth.json") if home else ctx.path("~/.grok/auth.json")
    root = ctx.read_json(path)
    if not isinstance(root, dict):
        return None
    oidc = legacy = None
    for scope, entry in root.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not entry["key"].strip():
            continue
        if scope.startswith(OIDC_SCOPE_PREFIX):
            oidc = entry
        elif "/sign-in" in scope:
            legacy = entry
    return oidc or legacy


def _label(minutes: float | None, reset: datetime | None, now: datetime) -> str:
    """Weekly or monthly, as CodexBar labels the pool; "Credits" otherwise."""
    seconds = minutes * 60 if minutes is not None else (reset - now).total_seconds() if reset else None
    if seconds is not None and seconds > 3600:
        days = round(seconds / 86400)
        if 4 <= days <= 12:
            return period_label(10080)
        if 20 <= days <= 45:
            return "Month"
    if minutes is None and reset is not None:
        return period_label(10080)  # Grok's untyped credit pool is the weekly one.
    return "Credits"


def credits(data: Any, now: datetime) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None] | None:
    """(window, balance, plan) from a credits answer; None when it is not one."""
    config = dig(data, "config")
    if not isinstance(config, dict):
        return None
    period_end = _date(dig(config, "currentPeriod", "end"))
    reset = period_end or _date(config.get("billingPeriodEnd"))
    start = _date(dig(config, "currentPeriod", "start") if period_end else config.get("billingPeriodStart"))
    minutes = None
    if start and reset and reset > start and start <= now:
        minutes = (reset - start).total_seconds() // 60 or None

    percent = num(config.get("creditUsagePercent"), allow_negative=True)
    if percent is None:
        cap = num(dig(config, "onDemandCap", "val"))
        used = num(dig(config, "onDemandUsed", "val"))
        if cap and used is not None:
            percent = used / cap * 100

    wallet = None
    prepaid = config.get("prepaidBalance")
    if isinstance(prepaid, dict):
        # USD cents; proto3 JSON drops a zero scalar, so {} is a real $0.00.
        cents = num(prepaid["val"]) if "val" in prepaid else (0 if not prepaid else None)
        if cents is not None and float(cents).is_integer():
            wallet = balance("prepaid", "Prepaid", cents / 100, "USD")

    if percent is None and reset is None and wallet is None:
        return None
    usage = None
    if percent is not None:
        usage = window("credits", _label(minutes, reset, now), used_percent=percent, reset_at=reset.isoformat() if reset else None)
    return usage, wallet, _plan(config.get("subscriptionTier") or dig(data, "subscriptionTier"))


def usage_command(ctx: Context) -> dict[str, Any] | None:
    """`grok usage --json`, accepted only when complete, as CodexBar does."""
    if not ctx.which("grok"):
        return None
    result = ctx.run(["grok", "usage", "--json"], timeout=15)
    if result is None or result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("status") != "ok" or "partialFailure" not in data or data["partialFailure"] is not None:
        return None
    percent = num(data.get("usedPercent"))
    if percent is None or percent > 100:
        return None
    reset = _date(data.get("resetsAt"))
    weekly = str(data.get("period") or "").lower() == "weekly"
    label = period_label(10080) if weekly else _label(None, reset, ctx.now()) if reset else "Credits"
    return ok([window("credits", label, used_percent=percent, reset_at=reset.isoformat() if reset else None)], detail=_plan(data.get("plan")))


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = normalized_token(ctx.setting("token", ("GROK_OAUTH_TOKEN",)))
    entry = None
    expired = False
    if not token:
        entry = auth_entry(ctx)
        if entry:
            expires = _date(entry.get("expires_at"))
            expired = expires is not None and ctx.now() >= expires
            if not expired:
                token = entry["key"].strip()
    has_cli = bool(ctx.which("grok"))
    if not token and not entry and not has_cli:
        return None

    response = None
    if token:
        headers = {"x-xai-token-auth": "xai-grok-cli"}
        response = ctx.get(f"{PROXY}/billing?format=credits", bearer=token, headers=headers)
        parsed = credits(response.data, ctx.now()) if response.ok else None
        if parsed and (parsed[0] or parsed[1]):
            usage, wallet, plan = parsed
            settings = ctx.get(f"{PROXY}/settings", bearer=token, headers=headers, timeout=2)
            if settings.ok:
                plan = _plan(dig(settings.data, "subscription_tier_display")) or plan
            if not plan and entry:
                mode = str(entry.get("auth_mode") or "").strip()
                plan = "SuperGrok" if mode.lower() == "oidc" else None
            return ok([usage], balances=[wallet], detail=plan)

    # No bearer, a rejected one, or a period-only answer: the CLI renews its
    # own login, so its usage command can still have the percentage.
    command = usage_command(ctx)
    if command:
        return command
    if response is not None:
        if not response.ok:
            return failure(response, "Grok billing request")
        if credits(response.data, ctx.now()) is None:
            return error("Grok answered the billing request without credits data")
        return error("Grok reported a billing period but no credit usage")
    if expired:
        return unauthenticated("Grok login expired; run `grok login`")
    return unauthenticated("Run `grok login` to read SuperGrok usage")
