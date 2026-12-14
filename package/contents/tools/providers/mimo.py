# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's mimo.ts and Providers/MiMo (https://github.com/steipete/CodexBar, MIT).
"""Xiaomi MiMo: Token Plan credits and the console balance.

Three sources, in CodexBar's order:

1. a Token Plan API key (tp-…) against the regional token_plan endpoint.
   Its failures are final: a key never falls back to a browser session;
2. a mimo.mi.com console session (mimo-mi-st_serviceToken + userId cookies)
   for the cash balance and the plan's credit usage;
3. when the console session is missing or rejected, the opt-in local
   accounting cache that CodexBar's Scripts/mimo-usage.py writes. That is local
   token counting, not a platform quota, so it only fills the detail line.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ._sdk import (
    Context,
    balance,
    cookie_pairs,
    dig,
    error,
    failure,
    iso,
    num,
    ok,
    unauthenticated,
    window,
)

SPEC = {
    "id": "mimo",
    "name": "Xiaomi MiMo",
    "shortName": "X",
    "symbol": "mimo-symbolic.svg",
    "url": "https://mimo.mi.com/platform/console/balance",
    "defaultDetail": "Add a MiMo Token Plan key or a mimo.mi.com session cookie",
    "auth": "api",
    "setup": "apiKey (Token Plan tp- key) in providers.json, or MIMO_API_KEY; region \"cn\" (default) or "
             "\"sgp\", or MIMO_TOKEN_PLAN_REGION; else cookie (mimo-mi-st_serviceToken and userId) or "
             "browser cookies; local fallback ~/.codexbar/mimo-local-usage.json (MIMO_LOCAL_USAGE_PATH)",
    "source": "GET https://token-plan-{cn|sgp}.xiaomimimo.com/v1/platform/token_plan; web: "
              "GET https://mimo.mi.com/api/v1/balance, tokenPlan/detail, tokenPlan/usage",
    "values": "Token Plan credits used of the period's allowance; console balance; plan name",
    "icon": {"from": "Lobe Icons xiaomimimo.svg", "license": "MIT", "mark": "Xiaomi MiMo logo", "owner": "Xiaomi"},
}

REGIONS = ("cn", "sgp")
WEB_BASE = "https://mimo.mi.com/api/v1"
REQUIRED_COOKIES = ("mimo-mi-st_serviceToken", "userId")
KNOWN_COOKIES = REQUIRED_COOKIES + ("mimo-mi-st_ph", "mimo-mi-st_slh")
PLAN_DATE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/143.0.0.0 Safari/537.36")
LOCAL_STALE_SECONDS = 12 * 60 * 60


def plan_title(code: Any) -> str | None:
    return code.strip().title() if isinstance(code, str) and code.strip() else None


def plan_date(value: Any) -> str | None | bool:
    """A Token Plan timestamp ("2026-12-11 23:59:59", documented as UTC);
    None when absent, False when malformed."""
    if value is None:
        return None
    if not isinstance(value, str) or not PLAN_DATE.match(value):
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return parsed.isoformat()


def count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


# --- Token Plan API ------------------------------------------------------------


def token_plan(ctx: Context, key: str) -> dict[str, Any]:
    region = str(ctx.setting("region", ("MIMO_TOKEN_PLAN_REGION",), "cn")).strip().lower()
    if region not in REGIONS:
        return error("MiMo region must be cn or sgp")
    response = ctx.get(f"https://token-plan-{region}.xiaomimimo.com/v1/platform/token_plan", bearer=key)
    if not response.ok:
        return failure(response, "MiMo Token Plan request")
    invalid = error("MiMo returned an unrecognized Token Plan response")
    root = response.data
    if not isinstance(root, dict) or root.get("object") != "token_plan":
        return invalid
    quota = root.get("quota")
    period = root.get("period") if isinstance(root.get("period"), dict) else None
    if not isinstance(quota, dict) or period is None:
        return invalid
    total, used, remaining = (count(quota.get(k)) for k in ("total_credits", "used_credits", "remaining_credits"))
    if total is None or used is None or remaining is None or remaining != max(0, total - used):
        return invalid
    start, end = plan_date(period.get("start_at")), plan_date(period.get("end_at"))
    if start is False or end is False or (start and end and end <= start):
        return invalid
    plan = plan_title(root.get("plan_code"))
    if total == 0:
        return ok(detail=" · ".join(filter(None, [plan, "No Token Plan credits"])))
    return ok([window("credits", "Credits", used=used, limit=total, reset_at=end)], detail=plan)


# --- console session -----------------------------------------------------------


def session_header(raw: str) -> str | None:
    """Only the MiMo cookies, and only when both required ones are present."""
    values: dict[str, str] = {}
    for name, value in cookie_pairs(raw).items():
        if name in KNOWN_COOKIES and value:
            values[name] = value
    if not all(name in values for name in REQUIRED_COOKIES):
        return None
    return "; ".join(f"{name}={values[name]}" for name in sorted(values))


def web_base(ctx: Context) -> str | None:
    raw = str(ctx.env.get("MIMO_API_URL", "")).strip()
    if not raw:
        return WEB_BASE
    if raw.lower().startswith("http://"):
        return None
    if not raw.lower().startswith("https://"):
        if "://" in raw:
            return None
        raw = "https://" + raw
    return raw.rstrip("/")


def console_get(ctx: Context, url: str, cookie: str) -> Any:
    return ctx.get(url, headers={
        "Accept": "application/json, text/plain, */*",
        "Cookie": cookie,
        "Accept-Language": "en-US,en;q=0.9",
        "x-timeZone": "UTC+00:00",
        "Origin": "https://mimo.mi.com",
        "Referer": "https://mimo.mi.com/platform/console/balance",
        "User-Agent": BROWSER_UA,
    })


def console(ctx: Context, base: str, cookie: str) -> dict[str, Any]:
    response = console_get(ctx, f"{base}/balance", cookie)
    if response.status in (401, 403) or 300 <= response.status < 400:
        return unauthenticated("MiMo session expired; sign in at mimo.mi.com again")
    if not response.ok:
        return failure(response, "MiMo balance request")
    root = response.data
    if not isinstance(root, dict):
        # An expired session is redirected to the HTML login page.
        return unauthenticated("MiMo session expired; sign in at mimo.mi.com again")
    if root.get("code") in (401, 403):
        return unauthenticated("MiMo session expired; sign in at mimo.mi.com again")
    if root.get("code") != 0:
        message = root.get("message") if isinstance(root.get("message"), str) else ""
        return error(f"MiMo balance error: {message.strip() or root.get('code')}")
    data = root.get("data")
    amount = num(dig(data, "balance"), allow_negative=True)
    currency = dig(data, "currency")
    if amount is None or not isinstance(currency, str) or not currency.strip():
        return error("MiMo answered without a balance")

    plan, period_end = None, None
    detail = console_get(ctx, f"{base}/tokenPlan/detail", cookie)
    if detail.ok and dig(detail.data, "code") == 0:
        plan = plan_title(dig(detail.data, "data", "planCode"))
        end = plan_date(dig(detail.data, "data", "currentPeriodEnd"))
        period_end = end or None
    credits = None
    usage = console_get(ctx, f"{base}/tokenPlan/usage", cookie)
    item = dig(usage.data, "data", "monthUsage", "items", 0) if usage.ok and dig(usage.data, "code") == 0 else None
    if isinstance(item, dict):
        credits = window("credits", "Credits", used=count(item.get("used")), limit=count(item.get("limit")),
                         reset_at=period_end)
    return ok([credits], balances=[balance("balance", "Balance", amount, currency.strip())], detail=plan)


# --- local accounting fallback ----------------------------------------------------


def local_path(ctx: Context) -> str:
    override = str(ctx.env.get("MIMO_LOCAL_USAGE_PATH", "")).strip()
    return override or "~/.codexbar/mimo-local-usage.json"


def tokens(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def local_usage(ctx: Context) -> dict[str, Any] | None:
    """The local wrapper's token counts as a detail line; None without a cache."""
    path = ctx.path(local_path(ctx))
    if not path.is_file():
        return None
    data = ctx.read_json(path)
    windows = dig(data, "windows")
    if not isinstance(windows, dict) or not all(isinstance(windows.get(k), dict) for k in ("today", "week", "all_time")):
        return error("MiMo local usage cache is unreadable or malformed")

    def total(name: str) -> int:
        return sum(int(num(windows[name].get(key)) or 0) for key in ("input", "output", "cache_read", "cache_create"))

    parts = ["Local"]
    for name, label in (("today", "today"), ("week", "week"), ("all_time", "total")):
        if total(name) > 0:
            parts.append(f"{tokens(total(name))} {label}")
    parts.append(f"{int(num(data.get('sessions_scanned')) or 0)} sessions")
    updated = iso(data.get("updated_at"))
    if updated:
        stamp = datetime.fromisoformat(updated).timestamp()
    else:
        try:
            stamp = path.stat().st_mtime
        except OSError:
            stamp = ctx.now().timestamp()
    age = ctx.now().timestamp() - stamp
    if age > LOCAL_STALE_SECONDS:
        parts.append(f"stale {int(age // 86400)}d" if age >= 86400 else f"stale {max(1, int(age // 3600))}h")
    return ok(detail=" · ".join(parts))


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("MIMO_API_KEY",))
    if key:
        return token_plan(ctx, key)

    pasted = ctx.setting("cookie") if str(ctx.config.get("cookieSource", "auto")).lower() != "off" else None
    header = ctx.cookie(["mimo.mi.com", "mi.com"], required=["mimo-mi-st_serviceToken"])
    cookie = session_header(header) if header else None
    record = None
    if cookie:
        base = web_base(ctx)
        if base is None:
            return error("MIMO_API_URL must be an HTTPS URL or a bare host")
        record = console(ctx, base, cookie)
        if record["state"] != "unauthenticated":
            return record
    elif header or pasted:
        record = unauthenticated("MiMo needs the mimo-mi-st_serviceToken and userId cookies")
    return local_usage(ctx) or record
