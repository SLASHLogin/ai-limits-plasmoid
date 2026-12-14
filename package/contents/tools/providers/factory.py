# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's FactoryStatusProbe.swift and FactorySettingsReader.swift (https://github.com/steipete/CodexBar, MIT).
"""Factory (Droid): token rate limits, or the legacy Standard/Premium pools.

/api/app/auth/me identifies the organization; /api/billing/limits answers
accounts on token-rate-limits billing (5h, weekly, monthly, plus Core
pools); older accounts fall back to /api/organization/subscription/usage.
An API key is sent as a bearer; a pasted app.factory.ai cookie is sent as
is, with its access-token cookie as the bearer.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta
from typing import Any

from ._sdk import Context, balance, cookie_pairs, dig, error, failure, iso, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "factory",
    "name": "Droid",
    "shortName": "F",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.factory.ai/settings/billing",
    "defaultDetail": "Add a Factory API key or an app.factory.ai cookie to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or FACTORY_API_KEY, or FACTORY_API_KEY in ~/.factory/.env; "
             "or an app.factory.ai cookie (wos-session / access-token)",
    "source": "GET https://api.factory.ai/api/app/auth/me, /api/billing/limits, "
              "and /api/organization/subscription/usage",
    "values": "5-hour, weekly, and monthly token limits (and Core pools), extra usage balance (USD); "
              "or Standard and Premium token usage on legacy plans",
    "icon": None,
}

APP = "https://app.factory.ai"
API = "https://api.factory.ai"
SESSION_COOKIES = ("wos-session", "__Secure-next-auth.session-token", "next-auth.session-token",
                   "__Secure-authjs.session-token", "__Host-authjs.csrf-token", "authjs.session-token",
                   "session", "access-token")
AUTH_SESSION_COOKIES = ("__Secure-next-auth.session-token", "next-auth.session-token",
                        "__Secure-authjs.session-token", "authjs.session-token")
UNLIMITED = 1_000_000_000_000


class SignedOut(Exception):
    pass


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


# --- credentials -------------------------------------------------------------


def dotenv_key(ctx: Context) -> str | None:
    text = ctx.read_text("~/.factory/.env") or ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, sep, value = line.partition("=")
        if sep and key.strip() == "FACTORY_API_KEY" and value.strip():
            return value.strip()
    return None


def cookie_bearer(header: str) -> str | None:
    pairs = cookie_pairs(header)
    access = pairs.get("access-token")
    session = next((pairs[name] for name in AUTH_SESSION_COOKIES if pairs.get(name)), None)
    legacy = pairs.get("session")
    for candidate in (access, session, legacy):
        if candidate and "." in candidate:
            return candidate
    return access or session


def jwt_subject(token: str | None) -> str | None:
    if not token or token.count(".") < 2:
        return None
    part = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (ValueError, TypeError):
        return None
    subject = claims.get("sub") if isinstance(claims, dict) else None
    return subject.strip() if isinstance(subject, str) and subject.strip() else None


# --- requests ------------------------------------------------------------------


def get(ctx: Context, url: str, cookie: str, bearer: str | None, *, params: dict[str, str] | None = None,
        is_auth: bool = False) -> Any:
    headers = {
        "Content-Type": "application/json",
        "Origin": APP,
        "Referer": f"{APP}/",
        "x-factory-client": "web-app",
    }
    if cookie:
        headers["Cookie"] = cookie
    response = ctx.get(url, headers=headers, bearer=bearer, params=params, timeout=15)
    if response.status == 401 or (response.status == 403 and not is_auth):
        raise SignedOut()
    if not response.ok:
        raise Failed(failure(response, "Factory request"))
    if response.data is None:
        raise Failed(error("Factory answered without JSON"))
    return response.data


# --- records -------------------------------------------------------------------


def rate_window(id: str, label: str, data: Any, now) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    used = num(data.get("usedPercent"), allow_negative=True)
    seconds = num(data.get("secondsRemaining"))
    end = iso(data.get("windowEnd"))
    reset = None
    if seconds:
        reset = (now + timedelta(seconds=seconds)).isoformat()
    elif end and datetime.fromisoformat(end) > now:
        reset = end
    # Factory leaves stale values after a short window expires; the web app
    # treats that as reset, and so does CodexBar.
    if reset is None and end is not None and seconds is None:
        used = 0
    if used is None:
        return None
    return window(id, label, used_percent=used, reset_at=reset)


def has_usage(pool: dict[str, Any]) -> bool:
    for key in ("fiveHour", "weekly", "monthly"):
        item = pool.get(key) if isinstance(pool.get(key), dict) else {}
        if (num(item.get("usedPercent")) or 0) > 0 or item.get("windowEnd") is not None \
                or item.get("secondsRemaining") is not None:
            return True
    return False


def pool_windows(pool: dict[str, Any], prefix: str, now) -> list[Any]:
    lead = f"{prefix} " if prefix else ""
    key = prefix.lower() + "-" if prefix else ""
    return [
        rate_window(f"{key}5h", lead + period_label(300), pool.get("fiveHour"), now),
        rate_window(f"{key}7d", lead + period_label(10080), pool.get("weekly"), now),
        rate_window(f"{key}month", lead + "Month", pool.get("monthly"), now),
    ]


def legacy_percent(pool: Any) -> float | None:
    if not isinstance(pool, dict):
        return None
    used = num(pool.get("userTokens")) or 0
    allowance = num(pool.get("totalAllowance")) or 0
    ratio = num(pool.get("usedRatio"), allow_negative=True)
    reliable = 0 < allowance <= UNLIMITED
    if ratio is not None and not (ratio == 0 and used > 0 and reliable):
        if -0.001 <= ratio <= 1.001:
            return min(100.0, max(0.0, ratio * 100))
        if not reliable and -0.1 <= ratio <= 100.1:
            return min(100.0, max(0.0, ratio))
    if allowance <= 0:
        return None
    reference = allowance if reliable else 100_000_000
    return min(100.0, used / reference * 100)


def identity(auth: dict[str, Any], overage: Any) -> str | None:
    tier = dig(auth, "organization", "subscription", "factoryTier")
    plan = dig(auth, "organization", "subscription", "orbSubscription", "plan", "name")
    parts = []
    if isinstance(tier, str) and tier.strip():
        parts.append(f"Factory {tier.strip().capitalize()}")
    if isinstance(plan, str) and plan.strip() and "factory" not in plan.lower() \
            and plan.strip().lower() != str(tier or "").strip().lower():
        parts.append(plan.strip())
    if isinstance(overage, str) and overage.strip():
        parts.append(f"Fallback: {overage.strip()}")
    return " · ".join(parts) or None


def read(ctx: Context, base: str, cookie: str, bearer: str | None) -> dict[str, Any]:
    auth = get(ctx, f"{base}/api/app/auth/me", cookie, bearer, is_auth=True)
    auth = auth if isinstance(auth, dict) else {}
    profile = auth.get("userProfile") if isinstance(auth.get("userProfile"), dict) else {}
    user_id = profile.get("id") if isinstance(profile.get("id"), str) and profile["id"].strip() else jwt_subject(bearer)
    now = ctx.now()

    try:
        limits = get(ctx, f"{API}/api/billing/limits", cookie, bearer)
    except (SignedOut, Failed):
        limits = None
    if isinstance(limits, dict) and limits.get("usesTokenRateLimitsBilling") is True \
            and isinstance(limits.get("limits"), dict) and isinstance(limits["limits"].get("standard"), dict):
        pools = limits["limits"]
        windows = pool_windows(pools["standard"], "", now)
        if isinstance(pools.get("core"), dict) and has_usage(pools["core"]):
            windows += pool_windows(pools["core"], "Core", now)
        cents = num(limits.get("extraUsageBalanceCents"))
        extra = balance("extra", "Extra", cents / 100, "USD") if cents is not None else None
        return ok(windows, balances=[extra], detail=identity(auth, limits.get("overagePreference")))

    params = {"useCache": "true"}
    if user_id:
        params["userId"] = user_id.strip()
    data = get(ctx, f"{base}/api/organization/subscription/usage", cookie, bearer, params=params)
    usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
    period_end = iso(usage.get("endDate"))
    windows = []
    for key, label in (("standard", "Standard"), ("premium", "Premium")):
        percent = legacy_percent(usage.get(key))
        if percent is not None:
            windows.append(window(key, label, used_percent=percent, reset_at=period_end))
    return ok(windows, detail=identity(auth, None))


def attempt(ctx: Context, bases: list[str], cookie: str, bearer: str | None) -> dict[str, Any]:
    first_failure = None
    for base in bases:
        try:
            return read(ctx, base, cookie, bearer)
        except SignedOut:
            first_failure = first_failure or unauthenticated(
                "Factory rejected the credential; regenerate the API key or sign in at app.factory.ai again")
        except Failed as failed:
            if first_failure is None or first_failure.get("state") != "unauthenticated":
                first_failure = failed.record
    return first_failure or error("Factory usage request failed")


def fetch(ctx: Context) -> dict[str, Any] | None:
    api_key = ctx.secret("apiKey", env=("FACTORY_API_KEY",)) or dotenv_key(ctx)
    cookie = ctx.cookie(["factory.ai", "app.factory.ai", "auth.factory.ai"], required=SESSION_COOKIES)
    if not api_key and not cookie:
        return None
    record = None
    if api_key:
        record = attempt(ctx, [API, APP], "", api_key)
        # Auto mode: a rejected or failing key falls back to the web session.
        if record["state"] in ("ok", "unknown") or not cookie:
            return record
    return attempt(ctx, [API, APP], cookie, cookie_bearer(cookie))
