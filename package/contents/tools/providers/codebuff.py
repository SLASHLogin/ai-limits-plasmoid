# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's CodebuffUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Codebuff: the credit quota and, for a CLI login, the weekly rate limit.

POST /api/v1/usage answers both an API key and the session token the
`codebuff` CLI (formerly manicode) writes on login. Only the session token
also reads /api/user/subscription, which carries the tier and the weekly
rate-limit window; CodexBar does the same.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, dig, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "codebuff",
    "name": "Codebuff",
    "shortName": "CB",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://www.codebuff.com/usage",
    "defaultDetail": "Add a Codebuff API key or run codebuff login to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or CODEBUFF_API_KEY, or `codebuff login` (~/.config/manicode/credentials.json)",
    "source": "POST https://www.codebuff.com/api/v1/usage and GET /api/user/subscription",
    "values": "Credit quota with its reset, weekly rate limit (CLI login), plan tier",
    "icon": None,
}

DEFAULT_BASE = "https://www.codebuff.com"


def first(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def session_token(ctx: Context) -> str | None:
    data = ctx.read_json("~/.config/manicode/credentials.json")
    return text(dig(data, "default", "authToken")) or text(dig(data, "authToken"))


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("CODEBUFF_API_KEY",))
    from_session = False
    if not token:
        token = session_token(ctx)
        from_session = token is not None
    if not token:
        return None
    base = str(ctx.setting("apiUrl", ("CODEBUFF_API_URL",), DEFAULT_BASE)).rstrip("/")
    if not base.startswith("https://"):
        return error("CODEBUFF_API_URL must be an https:// URL")

    response = ctx.post(f"{base}/api/v1/usage", bearer=token, json_body={"fingerprintId": "codexbar-usage"},
                        timeout=15)
    if response.status in (401, 403):
        hint = "run codebuff login again" if from_session else "update it in providers.json"
        return unauthenticated(f"Codebuff rejected the credential; {hint}")
    if not response.ok:
        return failure(response, "Codebuff usage request")
    usage = response.data
    if not isinstance(usage, dict):
        return error("Codebuff answered the usage request without JSON")

    used = first(num(usage.get("usage")), num(usage.get("used")))
    total = first(num(usage.get("quota")), num(usage.get("limit")))
    remaining = first(num(usage.get("remainingBalance"), allow_negative=True),
                      num(usage.get("remaining"), allow_negative=True))
    credits = None
    if total is not None and total > 0:
        credits = window("credits", "Credits", used=used, remaining=remaining if used is None else None,
                         limit=total, reset_at=usage.get("next_quota_reset"))
    leftover = None
    if credits is None and remaining is not None:
        leftover = balance("credits", "Credits", remaining, unit="credits")

    weekly = None
    tier = None
    if from_session:
        subscription_response = ctx.get(f"{base}/api/user/subscription", bearer=token, timeout=15)
        data = subscription_response.data if subscription_response.ok else None
        if isinstance(data, dict):
            plan = data.get("subscription") if isinstance(data.get("subscription"), dict) else {}
            rate = data.get("rateLimit") if isinstance(data.get("rateLimit"), dict) else {}
            limit = first(num(rate.get("weeklyLimit")), num(rate.get("limit")))
            if limit is not None and limit > 0:
                # No usage figure means no window, not an untouched one.
                weekly_used = first(num(rate.get("weeklyUsed")), num(rate.get("used")))
                if weekly_used is not None:
                    weekly = window("weekly", "7d", used=min(weekly_used, limit), limit=limit,
                                    reset_at=rate.get("weeklyResetsAt"))
            tier = text(plan.get("displayName")) or text(data.get("displayName")) or text(plan.get("tier")) \
                or text(data.get("tier")) or text(plan.get("scheduledTier"))

    parts = []
    if tier:
        parts.append(tier[:1].upper() + tier[1:])
    if usage.get("autoTopupEnabled") is True or usage.get("auto_topup_enabled") is True:
        parts.append("auto top-up")
    return ok([credits, weekly], balances=[leftover], detail=" · ".join(parts) or None)
