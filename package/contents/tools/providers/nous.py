# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's nous.js and NousSettingsReader.swift (https://github.com/steipete/CodexBar, MIT).
"""Nous Portal: subscription usage windows, legacy monthly credits, top-ups.

The account endpoint answers only the Hermes Agent OAuth access token, which
Hermes keeps in ~/.hermes/auth.json. That token is read, never refreshed:
Nous rotates refresh tokens on every use and revokes the whole session on
replay, so renewing it here would log Hermes out. When it expires the row
asks the user to run `hermes`, which renews it.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from ._sdk import Context, balance, dig, error, failure, iso, ok, period_label, unauthenticated, window

SPEC = {
    "id": "nous",
    "name": "Nous Portal",
    "shortName": "N",
    "symbol": "nous-symbolic.svg",
    "url": "https://portal.nousresearch.com/usage",
    "defaultDetail": "Sign in with Hermes Agent (`hermes auth add nous`) to read usage",
    "auth": "oauth",
    "setup": "Sign in with `hermes auth add nous` (reads ~/.hermes/auth.json, or $HERMES_HOME/auth.json); "
             "or accessToken in providers.json / NOUS_PORTAL_ACCESS_TOKEN",
    "source": "GET https://portal.nousresearch.com/api/oauth/account",
    "values": "Daily, weekly, and monthly usage windows (or the legacy monthly credit grant), "
              "large-model allowance, top-up and total usable credits",
    "icon": {"from": "Lobe Icons nousresearch.svg", "license": "MIT", "mark": "Nous Research logo",
             "owner": "Nous Research"},
}

DEFAULT_PORTAL = "https://portal.nousresearch.com"
TRUSTED_HOST = "nousresearch.com"
EXPIRY_SKEW = timedelta(seconds=60)
GAUGE_MINUTES = {"day": 1440, "week": 10080, "month": 43200}
DECIMAL = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class ParseFailure(Exception):
    pass


# --- credentials ---------------------------------------------------------------


def parse_time(value: Any) -> datetime | None:
    text = iso(value) if isinstance(value, str) else None
    return datetime.fromisoformat(text) if text else None


def jwt_expiry(token: str) -> datetime | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, TypeError):
        return None
    exp = claims.get("exp") if isinstance(claims, dict) else None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(float(exp), timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def stored_credential(state: Any) -> dict[str, Any] | None:
    if not isinstance(state, dict):
        return None
    token = state.get("access_token")
    if not isinstance(token, str) or not token.strip():
        return None
    token = token.strip()
    portal = state.get("portal_base_url")
    return {
        "token": token,
        "portal": portal.strip() if isinstance(portal, str) and portal.strip() else None,
        "expires": parse_time(state.get("expires_at")) or jwt_expiry(token),
    }


def parse_auth_file(root: Any) -> dict[str, Any] | None:
    """The three shapes Hermes writes: providers.nous, credential_pool.nous[], or a bare state."""
    if not isinstance(root, dict):
        return None
    found = stored_credential(dig(root, "providers", "nous"))
    if found:
        return found
    pool = dig(root, "credential_pool", "nous")
    if isinstance(pool, list):
        ranked = []
        for entry in pool:
            stored = stored_credential(entry)
            if not stored:
                continue
            agent = parse_time(entry.get("agent_key_expires_at"))
            priority = entry.get("priority") if isinstance(entry.get("priority"), int) else 0
            # Hermes' own choice: newest agent-key expiry, then access expiry, then lowest priority.
            ranked.append((agent.timestamp() if agent else 0.0,
                           stored["expires"].timestamp() if stored["expires"] else 0.0,
                           -priority, stored))
        if ranked:
            return max(ranked, key=lambda item: item[:3])[3]
    return stored_credential(root)


def https_origin(raw: Any) -> str | None:
    """An https origin with no path, query, or credentials; plain HTTP is refused everywhere."""
    if not isinstance(raw, str):
        return None
    value = raw.strip().rstrip("/")
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password:
        return None
    if parts.path or parts.query or parts.fragment:
        return None
    return value


def trusted(origin: str) -> bool:
    host = (urlsplit(origin).hostname or "").lower()
    return host == TRUSTED_HOST or host.endswith("." + TRUSTED_HOST)


def portal_url(ctx: Context, stored: str | None) -> str:
    override = https_origin(ctx.setting("baseUrl", ("NOUS_PORTAL_BASE_URL", "HERMES_PORTAL_BASE_URL")))
    if override:
        return override
    stored_origin = https_origin(stored)
    if stored_origin and trusted(stored_origin):
        return stored_origin
    return DEFAULT_PORTAL


def expired(expires: datetime | None, now: datetime) -> bool:
    return expires is not None and expires - now <= EXPIRY_SKEW


def credential(ctx: Context) -> tuple[str, str] | dict[str, Any] | None:
    """(token, portal), or a record explaining an expired login, or None."""
    now = ctx.now()
    token = ctx.secret("accessToken", env=("NOUS_PORTAL_ACCESS_TOKEN",))
    if token:
        if expired(jwt_expiry(token), now):
            return unauthenticated("The Nous Portal access token has expired; export a fresh one")
        return token, portal_url(ctx, None)

    custom = str(ctx.env.get("HERMES_HOME", "")).strip()
    # An explicit HERMES_HOME is exclusive, so a broken custom profile never borrows another's login.
    root = ctx.path(custom) if custom else ctx.home / ".hermes"
    saw_expired = False
    for name in ("auth.json", "shared/nous_auth.json"):
        stored = parse_auth_file(ctx.read_json(root / name))
        if not stored:
            continue
        if expired(stored["expires"], now):
            saw_expired = True
            continue
        return stored["token"], portal_url(ctx, stored["portal"])
    if saw_expired:
        return unauthenticated("Nous Portal login expired; run `hermes` to renew it")
    return None


# --- the account response --------------------------------------------------------


def obj(value: Any, field: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ParseFailure(field)
    return value


def amount(value: Any, field: str) -> float | None:
    """A money field: a finite number or a decimal string; absent stays None."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ParseFailure(field)
    if isinstance(value, str):
        if not DECIMAL.match(value.strip()):
            raise ParseFailure(field)
        value = float(value.strip())
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ParseFailure(field)
    return number


def gauge_windows(usage_window: Any, now: datetime) -> list[dict[str, Any]] | None:
    """Hermes Agent's gauge rules: integer used_bp 0..10000, scope all or top_tier,
    and an entry with an unknown scope, repeated id, or bad percent is dropped."""
    gauges = usage_window.get("gauges") if isinstance(usage_window, dict) else None
    if not isinstance(gauges, list):
        return None
    horizon_ms = (now.timestamp() + 366 * 86400) * 1000
    seen: set[str] = set()
    rolling: dict[str, dict[str, Any] | None] = {}
    extra: list[dict[str, Any] | None] = []
    for gauge in gauges:
        if not isinstance(gauge, dict):
            continue
        gauge_id = gauge.get("id").strip() if isinstance(gauge.get("id"), str) else ""
        scope = gauge.get("scope")
        used_bp = gauge.get("used_bp")
        if not gauge_id or gauge_id in seen or scope not in ("all", "top_tier"):
            continue
        if isinstance(used_bp, bool) or not isinstance(used_bp, (int, float)):
            continue
        if isinstance(used_bp, float) and not used_bp.is_integer():
            continue
        if not 0 <= used_bp <= 10000:
            continue
        seen.add(gauge_id)
        reset_ms = gauge.get("resets_at_ms")
        reset = None
        if (isinstance(reset_ms, int) and not isinstance(reset_ms, bool)
                and 0 < reset_ms <= horizon_ms):
            reset = reset_ms
        if scope == "all" and gauge_id in GAUGE_MINUTES:
            rolling[gauge_id] = window(gauge_id, period_label(GAUGE_MINUTES[gauge_id]),
                                       used_percent=used_bp / 100, reset_at=reset)
            continue
        label = gauge.get("label").strip() if isinstance(gauge.get("label"), str) else ""
        title = "Large models" if gauge_id == "top_tier" else (label or gauge_id)
        extra.append(window(f"nous-{gauge_id}"[:64], title, used_percent=used_bp / 100, reset_at=reset))
    if not rolling and not extra:
        return None
    return [rolling.get("day"), rolling.get("week"), rolling.get("month"), *extra]


def parse_account(data: Any, now: datetime) -> dict[str, Any]:
    root = obj(data, "expected an object")
    if root.get("error"):
        return error("Nous Portal account endpoint reported an error")
    subscription = obj(root.get("subscription"), "subscription")
    access = obj(root.get("paid_service_access"), "paid_service_access")
    monthly = amount(subscription.get("monthly_credits"), "monthly_credits")
    if monthly is not None and monthly < 0:
        raise ParseFailure("monthly_credits")
    remaining = amount(subscription.get("credits_remaining"), "credits_remaining")
    if remaining is None:
        remaining = amount(access.get("subscription_credits_remaining"), "subscription_credits_remaining")
    rollover = amount(subscription.get("rollover_credits"), "rollover_credits")
    purchased = amount(root.get("purchased_credits_remaining"), "purchased_credits_remaining")
    if purchased is None:
        purchased = amount(access.get("purchased_credits_remaining"), "purchased_credits_remaining")
    total = amount(access.get("total_usable_credits"), "total_usable_credits")
    windows = gauge_windows(root.get("usage_window"), now)
    if windows is None and all(value is None for value in (monthly, remaining, rollover, purchased, total)):
        raise ParseFailure("no credit amounts")

    renewal = subscription.get("current_period_end")
    if renewal is not None:
        if not isinstance(renewal, str) or iso(renewal) is None:
            raise ParseFailure("current_period_end")

    if windows is None:
        # Older plans: one monthly credit grant, measured in dollars.
        windows = []
        if monthly is not None and monthly > 0 and remaining is not None:
            windows.append(window("credits", "Month", remaining=min(monthly, max(0.0, remaining)),
                                  limit=monthly, reset_at=renewal, currency="USD"))

    plan = subscription.get("plan").strip() if isinstance(subscription.get("plan"), str) else ""
    if not plan and access.get("has_active_subscription") is True:
        plan = "Subscription"
    return ok(
        windows,
        balances=[
            balance("topup", "Top-up", purchased, "USD"),
            balance("usable", "Total usable", total, "USD"),
        ],
        detail=plan or None,
    )


def fetch(ctx: Context) -> dict[str, Any] | None:
    resolved = credential(ctx)
    if resolved is None or isinstance(resolved, dict):
        return resolved
    token, portal = resolved
    response = ctx.get(f"{portal}/api/oauth/account", bearer=token, timeout=15)
    if response.status == 401:
        return unauthenticated("Nous Portal rejected the access token; run `hermes` to renew it")
    if not response.ok:
        return failure(response, "Nous Portal account request")
    try:
        return parse_account(response.data, ctx.now())
    except ParseFailure as reason:
        return error(f"Unexpected Nous Portal account response ({reason})")
