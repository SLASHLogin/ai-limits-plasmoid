# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Providers/Kimi (https://github.com/steipete/CodexBar, MIT).
"""Kimi Code: the coding plan's 5-hour, weekly, and monthly quota.

Three credentials, tried in CodexBar's order:

1. a Kimi Code API key, against GET {api}/coding/v1/usages;
2. the official Kimi Code CLI's access token (~/.kimi-code/credentials/
   kimi-code.json), read-only and only while fresh: Kimi rotates refresh
   tokens, so refreshing here could sign the CLI out;
3. a kimi.com web session (the kimi-auth cookie/JWT), against the web billing
   gateway.

When a web session is available beside a key or CLI token it also supplies the
shared monthly pool and the plan title. Kimi Code is distinct from the
Moonshot Open Platform balance (see moonshot.py). CodexBar's macOS Desktop and
browser local-storage discovery is replaced by the pasted token or the shared
browser-cookie import.
"""

from __future__ import annotations

import base64
import json
import platform
import re
import socket
import uuid
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from ._sdk import (
    USER_AGENT,
    Context,
    Response,
    clamp_percent,
    cookie_pairs,
    dig,
    error,
    failure,
    iso,
    num,
    ok,
    period_label,
    unauthenticated,
    window,
)

SPEC = {
    "id": "kimi",
    "name": "Kimi Code",
    "shortName": "K",
    "symbol": "kimi-symbolic.svg",
    "url": "https://www.kimi.com/code/console",
    "defaultDetail": "Add a Kimi Code API key or sign in with the kimi CLI",
    "auth": "api",
    "setup": "apiKey in providers.json, or KIMI_CODE_API_KEY; else a fresh Kimi Code CLI login "
             "(~/.kimi-code, KIMI_CODE_HOME); else cookie (kimi-auth token or Cookie header), "
             "KIMI_AUTH_TOKEN, or browser cookies; region \"china\" (default, kimi.com) or "
             "\"international\" (kimi.ai)",
    "source": "GET https://api.kimi.com/coding/v1/usages; web: POST https://www.kimi.com/apiv2/"
              "kimi.gateway.billing.v1.BillingService/GetUsages and MembershipService/GetSubscriptionStats",
    "values": "5h rate limit, 7d request quota, monthly total usage pool, Code 7d share; plan name",
    "icon": {"from": "Lobe Icons kimi.svg", "license": "MIT", "mark": "Kimi logo", "owner": "Moonshot AI"},
}

REGIONS = {"china": "kimi.com", "international": "kimi.ai"}
ALIASES = {"cn": "china", "mainland": "china", "global": "international", "intl": "international"}
SESSION_MINUTES = 5 * 60
WEEKLY_MINUTES = 7 * 24 * 60
TIME_UNITS = {"TIME_UNIT_MINUTE": 1, "TIME_UNIT_HOUR": 60, "TIME_UNIT_DAY": 24 * 60}
# Names from Kimi's V1 membership goods catalog; unknown levels are shown as reported.
LEVELS = {
    "LEVEL_FREE": "Adagio",
    "LEVEL_TRIAL": "Andante",
    "LEVEL_BASIC": "Moderato",
    "LEVEL_INTERMEDIATE": "Allegretto",
    "LEVEL_ADVANCED": "Allegro",
}
COOKIE_ENV = ("KIMI_MANUAL_COOKIE", "KIMI_AUTH_TOKEN", "kimi_auth_token")
OAUTH_HOST_ENV = ("KIMI_CODE_OAUTH_HOST", "KIMI_OAUTH_HOST")
TOKEN_PATTERN = re.compile(r"(?i)kimi-auth\s*[=:]\s*([A-Za-z0-9._\-+=/]+)")
BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/143.0.0.0 Safari/537.36")


# --- settings ------------------------------------------------------------------


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", (), "china")).strip().strip("'\"").lower()
    raw = ALIASES.get(raw, raw)
    return raw if raw in REGIONS else "china"


def code_base(ctx: Context, domain: str) -> tuple[str | None, bool]:
    """The Code API base URL and whether it is an override; None when the
    override is not a plain HTTPS URL."""
    raw = ctx.setting("baseUrl", ("KIMI_CODE_BASE_URL",))
    if not raw:
        return f"https://api.{domain}", False
    parts = urlsplit(str(raw))
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None, True
    return str(raw).rstrip("/"), True


def usages_endpoint(base: str) -> str:
    path = urlsplit(base).path.strip("/")
    if path == "coding/v1" or path.endswith("/coding/v1"):
        return f"{base}/usages"
    if path == "coding" or path.endswith("/coding"):
        return f"{base}/v1/usages"
    return f"{base}/coding/v1/usages"


def code_home(ctx: Context) -> str:
    override = str(ctx.env.get("KIMI_CODE_HOME", "")).strip()
    return override.rstrip("/") if override else "~/.kimi-code"


def cli_credential(ctx: Context, region_id: str, overridden: bool) -> dict[str, Any] | None:
    """The Kimi Code CLI's saved login. Its file names no issuing host, so it
    is only trusted for the China region and the default endpoints."""
    if region_id != "china" or overridden or any(ctx.env.get(name, "").strip() for name in OAUTH_HOST_ENV):
        return None
    data = ctx.read_json(f"{code_home(ctx)}/credentials/kimi-code.json")
    if not isinstance(data, dict):
        return None
    access = data.get("access_token") if isinstance(data.get("access_token"), str) else ""
    refresh = data.get("refresh_token") if isinstance(data.get("refresh_token"), str) else ""
    if not access.strip() and not refresh.strip():
        return None
    return data


def fresh_cli_token(ctx: Context, credential: dict[str, Any]) -> str | None:
    access = credential.get("access_token")
    expires = num(credential.get("expires_at"))
    if not isinstance(access, str) or not access.strip() or expires is None:
        return None
    if expires <= (ctx.now() + timedelta(seconds=60)).timestamp():
        return None
    return access.strip()


def ascii_header(value: str) -> str:
    text = "".join(ch for ch in value if 0x20 <= ord(ch) <= 0x7E).strip()
    return text or "unknown"


def cli_identity_headers(ctx: Context) -> dict[str, str]:
    """The device identity the official CLI sends with its token. The CLI's
    device_id is reused when present but never created here."""
    device_id = (ctx.read_text(f"{code_home(ctx)}/device_id") or "").strip() or str(uuid.uuid4())
    version = USER_AGENT.rsplit("/", 1)[-1]
    release = platform.release()
    return {
        "X-Msh-Platform": "kimi_code_cli",
        "X-Msh-Version": version,
        "X-Msh-Device-Name": ascii_header(socket.gethostname()),
        "X-Msh-Device-Model": ascii_header(f"Linux {release} {platform.machine()}"),
        "X-Msh-Os-Version": ascii_header(release),
        "X-Msh-Device-Id": ascii_header(device_id),
    }


def token_from(raw: str) -> str | None:
    match = TOKEN_PATTERN.search(raw)
    if match:
        return match.group(1)
    text = raw.strip()
    if text.startswith("eyJ") and len(text.split(".")) == 3:
        return text
    return None


def web_token(ctx: Context, domain: str) -> tuple[str | None, bool]:
    """A kimi-auth web token, and whether one was pasted (even if unusable)."""
    if str(ctx.config.get("cookieSource", "auto")).lower() == "off":
        return None, False
    pasted = ctx.setting("cookie", COOKIE_ENV)
    if isinstance(pasted, str) and pasted:
        return token_from(pasted), True
    header = ctx.cookie([f"www.{domain}", domain], required=["kimi-auth"])
    return (cookie_pairs(header).get("kimi-auth") or None) if header else None, False


def jwt_claims(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, TypeError):
        return {}
    return claims if isinstance(claims, dict) else {}


# --- parsing -------------------------------------------------------------------


def duration_minutes(value: Any) -> int | None:
    duration = num(dig(value, "duration"))
    multiplier = TIME_UNITS.get(str(dig(value, "timeUnit")))
    if duration is None or duration <= 0 or multiplier is None:
        return None
    return int(duration * multiplier)


def detail_reset(detail: dict[str, Any]) -> str | None:
    for key in ("resetTime", "resetAt", "reset_time", "reset_at"):
        if detail.get(key) not in (None, ""):
            return iso(detail.get(key))
    return None


def ratio_percent(value: Any) -> float | None:
    ratio = num(value)
    return None if ratio is None else min(1.0, float(ratio)) * 100


def quota(id: str, pool: Any, detail: Any, minutes: int, count_minutes: int | None) -> tuple[float, str | None, dict] | None:
    """One lane from the ratio pool and/or the legacy request counts.

    The ratio pool wins unless the counts describe the same period (same
    length, resets within two seconds) and read higher. Counts whose used
    figure is unknown are left out rather than shown as 0.
    """
    ratio = None
    percent = ratio_percent(dig(pool, "used_ratio"))
    if percent is not None:
        reset = iso(dig(pool, "reset_time"))
        ratio = (percent, reset, window(id, period_label(minutes), used_percent=percent, reset_at=reset))

    counts = None
    if isinstance(detail, dict):
        limit = num(detail.get("limit"))
        used = num(detail.get("used"))
        remaining = num(detail.get("remaining"))
        if limit and limit > 0:
            if used is not None:
                counts = (used, limit)
            elif remaining is not None and remaining <= limit:
                counts = (limit - remaining, limit)
    if counts is None:
        return ratio
    used, limit = counts
    percent = clamp_percent(used / limit * 100)
    reset = detail_reset(detail)
    if ratio is not None:
        if count_minutes != minutes or percent <= ratio[0]:
            return ratio
        if reset is None or ratio[1] is None:
            return ratio
        if seconds_apart(reset, ratio[1]) > 2:
            return ratio
    label = period_label(count_minutes, period_label(minutes))
    return percent, reset, window(id, label, used=used, limit=limit, reset_at=reset)


def seconds_apart(first: str, second: str) -> float:
    return abs((datetime.fromisoformat(first) - datetime.fromisoformat(second)).total_seconds())


def monthly_lane(pools: dict[str, Any], stats: Any) -> dict[str, Any] | None:
    """The monthly Total usage pool shared by Kimi Code and the other Kimi
    features. A pool the Code API reports wins over web statistics."""
    pool = pools.get("limit_month_total")
    percent = ratio_percent(dig(pool, "used_ratio"))
    if percent is not None:
        return window("month", "Month", used_percent=percent, reset_at=dig(pool, "reset_time"))
    balance = dig(stats, "subscriptionBalance")
    if not isinstance(balance, dict):
        return None
    if balance.get("feature") not in (None, "FEATURE_OMNI") or balance.get("type") not in (None, "SUBSCRIPTION"):
        return None
    ratio = num(balance.get("amountUsedRatio"), allow_negative=True)
    if ratio is None:
        return None
    return window("month", "Month", used_percent=ratio * 100, reset_at=balance.get("expireTime"))


def code_weekly_lane(stats: Any, weekly: tuple[float, str | None, dict] | None) -> dict[str, Any] | None:
    limit = dig(stats, "ratelimitCode7d")
    if not isinstance(limit, dict) or limit.get("enabled") is False:
        return None
    ratio = num(limit.get("ratio"), allow_negative=True)
    if ratio is None:
        return None
    percent = clamp_percent(ratio * 100)
    reset = iso(limit.get("resetTime"))
    # Drop it only when it is provably the same quota as the weekly lane.
    if weekly is not None and reset and weekly[1] and abs(percent - weekly[0]) <= 1:
        if seconds_apart(reset, weekly[1]) <= 300:
            return None
    return window("code-7d", "Code 7d", used_percent=percent, reset_at=reset)


def lanes(weekly_detail: Any, rate_limits: Any, pools: Any, stats: Any = None) -> list[dict[str, Any] | None]:
    pools = pools if isinstance(pools, dict) else {}
    rate = dig(rate_limits, 0)
    rate_minutes = duration_minutes(dig(rate, "window")) if isinstance(dig(rate, "window"), dict) else SESSION_MINUTES
    session = quota("5h", pools.get("limit_5h"), dig(rate, "detail"), SESSION_MINUTES, rate_minutes)
    weekly = quota("7d", pools.get("limit_7d"), weekly_detail, WEEKLY_MINUTES, WEEKLY_MINUTES)
    return [
        session[2] if session else None,
        weekly[2] if weekly else None,
        monthly_lane(pools, stats),
        code_weekly_lane(stats, weekly),
    ]


def membership_plan(data: dict[str, Any]) -> str | None:
    level = dig(data, "user", "membership", "level")
    if not isinstance(level, str) or not level.strip() or level.strip() == "LEVEL_UNSPECIFIED":
        return None
    level = level.strip()
    version = data.get("version")
    if version is not None and version != "GOODS_VERSION_V1":
        return level
    return LEVELS.get(level, level)


# --- requests ------------------------------------------------------------------


def web_post(ctx: Context, domain: str, path: str, token: str, body: Any) -> Response:
    origin = f"https://www.{domain}"
    claims = jwt_claims(token)
    headers = {
        "Cookie": f"kimi-auth={token}",
        "Origin": origin,
        "Referer": f"{origin}/code/console",
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "User-Agent": BROWSER_UA,
        "connect-protocol-version": "1",
        "x-language": "en-US",
        "x-msh-platform": "web",
    }
    for header, claim in (("x-msh-device-id", "device_id"), ("x-msh-session-id", "ssid"), ("x-traffic-id", "sub")):
        if isinstance(claims.get(claim), str) and claims[claim]:
            headers[header] = claims[claim]
    return ctx.post(f"{origin}/apiv2/{path}", bearer=token, headers=headers, json_body=body)


def membership(ctx: Context, domain: str, token: str, want_plan: bool) -> tuple[Any, str | None]:
    """Optional web statistics and plan title; failures only drop the extras."""
    stats = None
    response = web_post(ctx, domain, "kimi.gateway.membership.v2.MembershipService/GetSubscriptionStats", token, {})
    if response.ok and isinstance(response.data, dict):
        stats = response.data
    plan = None
    if want_plan:
        response = web_post(ctx, domain, "kimi.gateway.membership.v2.MembershipService/GetSubscription", token, {})
        subscription = dig(response.data, "subscription") if response.ok else None
        title = dig(subscription, "goods", "title")
        if (isinstance(subscription, dict) and subscription.get("active") is True
                and subscription.get("status") == "SUBSCRIPTION_STATUS_ACTIVE"
                and isinstance(title, str) and title.strip()):
            plan = title.strip()
    return stats, plan


def code_usage(ctx: Context, base: str, token: str, domain: str, web: str | None,
               headers: dict[str, str] | None = None, what: str = "Kimi Code usage request") -> dict[str, Any]:
    response = ctx.get(usages_endpoint(base), bearer=token, headers=headers)
    if not response.ok:
        return failure(response, what)
    data = response.data
    if not isinstance(data, dict):
        return error("Kimi Code answered without usage data")
    pools = data.get("usages") if isinstance(data.get("usages"), dict) else {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
    if not any(lanes(usage, data.get("limits"), pools)):
        return error("Kimi Code reported no supported quota windows")
    plan = membership_plan(data)
    stats = None
    if web:
        stats, web_plan = membership(ctx, domain, web, plan is None)
        plan = plan or web_plan
    return ok(lanes(usage, data.get("limits"), pools, stats), detail=plan)


def web_usage(ctx: Context, domain: str, token: str) -> dict[str, Any]:
    response = web_post(ctx, domain, "kimi.gateway.billing.v1.BillingService/GetUsages", token,
                        {"scope": ["FEATURE_CODING"]})
    if response.status in (401, 403):
        return unauthenticated("Kimi session expired; paste a fresh kimi-auth token")
    if not response.ok:
        return failure(response, "Kimi web usage request")
    usages = dig(response.data, "usages")
    coding = None
    if isinstance(usages, list):
        coding = next((item for item in usages if isinstance(item, dict) and item.get("scope") == "FEATURE_CODING"), None)
    stats, plan = membership(ctx, domain, token, True)
    windows = lanes(dig(coding, "detail"), dig(coding, "limits"), {}, stats)
    # A lapsed Code plan can still have a usable membership quota.
    if coding is None and not any(windows):
        return error("Kimi reported no Kimi Code usage")
    return ok(windows, detail=plan)


def fetch(ctx: Context) -> dict[str, Any] | None:
    region_id = region(ctx)
    domain = REGIONS[region_id]
    api_key = ctx.secret("apiKey", env=("KIMI_CODE_API_KEY",))
    base, overridden = code_base(ctx, domain)
    cli = cli_credential(ctx, region_id, overridden)
    web, pasted = web_token(ctx, domain)
    if not api_key and not cli and not web:
        if pasted:
            return unauthenticated("The Kimi cookie has no kimi-auth token")
        return None
    console = f"https://www.{domain}/code/console"

    # Each source falls through to the next on failure; the last failure stands.
    if (api_key or cli) and base is None:
        return error("Kimi Code base URL must be an HTTPS URL")
    record: dict[str, Any] | None = None
    if api_key:
        record = code_usage(ctx, base, api_key, domain, web, what="Kimi Code API key request")
    if cli and not succeeded(record):
        token = fresh_cli_token(ctx, cli)
        if token is None:
            record = unauthenticated("Kimi Code CLI token expired; run kimi to renew it")
        else:
            record = code_usage(ctx, base, token, domain, web, cli_identity_headers(ctx), "Kimi Code CLI request")
            if record["state"] == "unauthenticated":
                record = unauthenticated("Kimi Code CLI token rejected; run kimi to sign in again")
    if web and not succeeded(record):
        record = web_usage(ctx, domain, web)
    if succeeded(record):
        record["sourceUrl"] = console
    return record


def succeeded(record: dict[str, Any] | None) -> bool:
    return record is not None and record.get("state") == "ok"
