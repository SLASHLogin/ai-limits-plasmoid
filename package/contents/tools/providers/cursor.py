# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Providers/Cursor (https://github.com/steipete/CodexBar, MIT).
"""Grok Build (formerly Cursor): the cursor.com plan, on-demand, and Grok Bot usage.

Every request carries a cursor.com session cookie. On Linux CodexBar finds
one in this order, and so does this module:

1. a pasted Cookie header (or one imported from the browser when opted in);
   it is the explicit choice, so a rejection is final;
2. the legacy session CodexBar stored in $XDG_DATA_HOME/CodexBar/cursor-session.json;
3. the Cursor app's own login: cursorAuth/accessToken in its VS Code state DB;
4. cursor-agent's login: accessToken in ~/.config/cursor/auth.json.

The two local logins are JWTs; cursor.com accepts them as the
WorkosCursorSessionToken cookie "<user id>::<jwt>". They are only read, never
refreshed, and skipped within a minute of expiry. A local login that cursor.com
rejects falls through to the next one.
"""

from __future__ import annotations

import base64
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ._sdk import Context, Response, dig, error, failure, money, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "cursor",
    "name": "Grok Build",
    "shortName": "B",
    "symbol": "cursor-symbolic.svg",
    "url": "https://cursor.com/dashboard?tab=usage",
    "defaultDetail": "Sign in to Cursor, run cursor-agent login, or paste a cursor.com cookie",
    "auth": "web",
    "setup": "Signed-in Cursor app or cursor-agent login (read automatically), "
             "or cookie (a cursor.com Cookie header) in providers.json",
    "source": "GET https://cursor.com/api/usage-summary, /api/usage, /api/dashboard/v2/usage-status; "
              "POST /api/dashboard/get-sand-usage-status",
    "values": "Monthly Total / Cursor / Third Party plan usage or legacy request quota, "
              "Grok Bot weekly allowance, on-demand spend cap (USD)",
    "icon": {"from": "Lobe Icons cursor.svg", "license": "MIT", "mark": "Cursor logo", "owner": "Anysphere, Inc."},
}

BASE = "https://cursor.com"
COOKIE_DOMAINS = ("cursor.com", "www.cursor.com", "cursor.sh", "authenticator.cursor.sh")
SESSION_COOKIES = (
    "WorkosCursorSessionToken",
    "__Secure-next-auth.session-token",
    "next-auth.session-token",
    "wos-session",
    "__Secure-wos-session",
    "authjs.session-token",
    "__Secure-authjs.session-token",
)
PLAN_NAMES = {
    "enterprise": "Enterprise", "express": "Start", "free": "Free", "free_trial": "Pro Trial",
    "hobby": "Hobby", "pro": "Pro", "pro_student": "Pro", "pro_plus": "Pro+", "team": "Team", "ultra": "Ultra",
}
USER_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class Rejected(Exception):
    """cursor.com answered 401/403: this session is not signed in."""


# --- local logins --------------------------------------------------------------


def jwt_payload(token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) < 2:
        return None
    segment = parts[1].replace("-", "+").replace("_", "/")
    segment += "=" * (-len(segment) % 4)
    try:
        payload = json.loads(base64.b64decode(segment))
    except (ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def jwt_user_id(payload: dict[str, Any]) -> str | None:
    subject = payload.get("sub")
    if not isinstance(subject, str):
        return None
    parts = [part for part in subject.split("|") if part]
    if not parts or not USER_ID.match(parts[-1]):
        return None
    return parts[-1]


def session_cookie(ctx: Context, token: str) -> str | None:
    """The cookie header for a usable local login, or None when it is not one."""
    payload = jwt_payload(token)
    if payload is None:
        return None
    user_id = jwt_user_id(payload)
    expires = num(payload.get("exp"))
    if user_id is None or expires is None or expires - ctx.now().timestamp() <= 60:
        return None
    return f"WorkosCursorSessionToken={user_id}%3A%3A{token}"


def decode_blob(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if not isinstance(value, (bytes, bytearray)):
        return None
    data = bytes(value)
    # BOM-less ASCII UTF-16LE is also valid UTF-8 with NULs, so test it first.
    if data and len(data) % 2 == 0 and all(0 < data[i] < 128 and data[i + 1] == 0 for i in range(0, len(data), 2)):
        return data.decode("utf-16-le")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("utf-16-le")
        except UnicodeDecodeError:
            return None


def app_token(path: Path) -> str | None:
    """Cursor's cursorAuth/accessToken, read without touching its directory."""
    if not path.is_file():
        return None
    no_wal = not Path(f"{path}-wal").exists() and not Path(f"{path}-shm").exists()
    modes = ["mode=ro"] + (["mode=ro&immutable=1"] if no_wal else [])
    for mode in modes:
        try:
            connection = sqlite3.connect(f"{path.as_uri()}?{mode}", uri=True, timeout=0.25)
        except sqlite3.Error:
            continue
        try:
            row = connection.execute(
                "SELECT value FROM ItemTable WHERE key = 'cursorAuth/accessToken' LIMIT 1").fetchone()
        except sqlite3.Error:
            continue
        finally:
            connection.close()
        token = decode_blob(row[0]) if row else None
        return token.strip() if token and token.strip() else None
    return None


def agent_token(ctx: Context, path: Path) -> str | None:
    data = ctx.read_json(path)
    token = data.get("accessToken") if isinstance(data, dict) else None
    return token.strip() if isinstance(token, str) and token.strip() else None


def stored_session(ctx: Context) -> str | None:
    """The legacy cookie list CodexBar kept in cursor-session.json, unexpired."""
    cookies = ctx.read_json(ctx.data_home / "CodexBar" / "cursor-session.json")
    if not isinstance(cookies, list):
        return None
    now = ctx.now().timestamp()
    pairs = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name, value = cookie.get("Name"), cookie.get("Value")
        if not isinstance(name, str) or not name or not isinstance(value, str):
            continue
        expires = num(cookie.get("Expires")) if cookie.get("Expires_isDate") is True else None
        if expires is not None and expires <= now:
            continue
        pairs.append(f"{name}={value}")
    return "; ".join(pairs) or None


# --- usage -----------------------------------------------------------------------


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def percent(used: Any, limit: Any) -> float | None:
    used_value, limit_value = num(used), num(limit)
    if used_value is None or limit_value is None or limit_value <= 0:
        return None
    return used_value / limit_value * 100


def plan_percent(summary: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    """Total, Cursor (Auto + Composer), and Third Party (API) percentages."""
    plan = dig(summary, "individualUsage", "plan") or {}
    auto = num(plan.get("autoPercentUsed"), allow_negative=True)
    api = num(plan.get("apiPercentUsed"), allow_negative=True)
    total = num(plan.get("totalPercentUsed"), allow_negative=True)
    if total is None and auto is not None and api is not None:
        total = (auto + api) / 2
    if total is None:
        total = auto if auto is not None else api
    if total is None:
        for block in (plan, dig(summary, "individualUsage", "overall"), dig(summary, "teamUsage", "pooled")):
            if isinstance(block, dict):
                total = percent(block.get("used"), block.get("limit"))
                if total is not None:
                    break
    return total, auto, api


def sand_window(sand: Any, ctx: Context) -> dict[str, Any] | None:
    """Grok Bot's included (weekly) or unexpired trial allowance."""
    if not isinstance(sand, dict):
        return None
    zero = sand.get("includedLimitZero")
    has_limit = (not zero) if isinstance(zero, bool) else sand.get("hasNonZeroIncludedLimit")
    trial_end = parse_time(sand.get("sandTrialExpiresAt"))
    has_trial = has_limit is not True and trial_end is not None and trial_end > ctx.now()
    used = num(sand.get("usagePercent"), allow_negative=True)
    if not (has_limit is True or has_trial) or used is None:
        return None
    reset = None if has_trial else parse_time(sand.get("nextResetTimestampUtc"))
    if reset is None:
        return window("grok-bot", "Grok Bot", used_percent=used)
    return window("grok-bot", f"Grok Bot {period_label(10080)}", used_percent=used, reset_at=reset.isoformat())


def unified_monthly(status: Any, ctx: Context) -> dict[str, Any] | None:
    usage = dig(status, "monthlyUsage")
    if dig(status, "availability") != "available" or not isinstance(usage, dict):
        return None
    used, limit = num(usage.get("usedCents")), num(usage.get("limitCents"))
    start, reset = parse_time(usage.get("periodStart")), parse_time(usage.get("resetsAt"))
    if used is None or limit is None or start is None or reset is None or not start <= ctx.now() < reset:
        return None
    return {"used": used / 100, "limit": limit / 100, "reset": reset.isoformat()}


def get(ctx: Context, path: str, cookie: str, **kwargs: Any) -> Response:
    return ctx.get(f"{BASE}{path}", headers={"Cookie": cookie}, **kwargs)


def optional(response: Response) -> Any:
    return response.data if response.status == 200 and response.error is None else None


def read_usage(ctx: Context, cookie: str, identity_user: str | None) -> dict[str, Any]:
    response = get(ctx, "/api/usage-summary", cookie)
    if response.status in (401, 403) and response.error is None:
        raise Rejected()
    if not response.ok:
        return failure(response, "Grok Build usage request")
    summary = response.data
    if not isinstance(summary, dict):
        return error("Grok Build answered the usage request without usage data")

    user = optional(get(ctx, "/api/auth/me", cookie))
    sand = optional(ctx.post(
        f"{BASE}/api/dashboard/get-sand-usage-status",
        headers={"Cookie": cookie, "Origin": BASE},
        json_body={},
    ))

    membership = summary.get("membershipType") if isinstance(summary.get("membershipType"), str) else None
    limit_type = summary.get("limitType") if isinstance(summary.get("limitType"), str) else ""
    is_unified = bool(membership and membership.lower().startswith("unified_") and limit_type.lower() == "user")

    unified = None
    requests = None
    if is_unified:
        unified = unified_monthly(optional(get(ctx, "/api/dashboard/v2/usage-status", cookie, params={"scope": "user"})), ctx)
    else:
        user_id = dig(user, "sub") if isinstance(dig(user, "sub"), str) else identity_user
        if user_id:
            gpt4 = dig(optional(get(ctx, "/api/usage", cookie, params={"user": user_id})), "gpt-4")
            if isinstance(gpt4, dict):
                used = num(gpt4.get("numRequestsTotal"))
                if used is None:
                    used = num(gpt4.get("numRequests"))
                limit = num(gpt4.get("maxRequestUsage"))
                if used is not None and limit is not None and limit > 0:
                    requests = (used, limit)

    cycle_end = parse_time(summary.get("billingCycleEnd"))
    reset = cycle_end.isoformat() if cycle_end else None
    grok_bot = sand_window(sand, ctx)
    weekly_pool = (
        requests is None and dig(sand, "isUnified") is True and grok_bot is not None
        and grok_bot.get("resetAt") is not None and parse_time(grok_bot["resetAt"]) > ctx.now()
    )

    windows: list[dict[str, Any] | None] = []
    if requests is not None:
        # Legacy request-based plans: the request quota replaces the monthly breakdown.
        windows.append(window("requests", "Requests", used=requests[0], limit=requests[1], reset_at=reset))
    elif weekly_pool:
        # The X Subscription's shared weekly pool replaces the stale monthly bars.
        grok_bot.update({"id": "weekly", "label": period_label(10080)})
        windows.append(grok_bot)
    else:
        total, auto, api = plan_percent(summary)
        if total is not None:
            windows.append(window("total", "Total", used_percent=total, reset_at=reset))
        if auto is not None:
            windows.append(window("cursor", "Cursor", used_percent=auto, reset_at=reset))
        if api is not None:
            windows.append(window("third-party", "Third Party", used_percent=api, reset_at=reset))
        windows.append(grok_bot)

    # On-demand spend: unified billing first, then a personal cap, then the team's.
    personal = dig(summary, "individualUsage", "onDemand") or {}
    team = dig(summary, "teamUsage", "onDemand") or {}
    personal_used = (num(personal.get("used")) or 0) / 100
    personal_limit = (num(personal.get("limit")) or 0) / 100
    team_limit = (num(team.get("limit")) or 0) / 100
    spend_reset = reset
    if unified is not None:
        used, limit, spend_reset = unified["used"], unified["limit"], unified["reset"]
    elif personal_limit <= 0 and team_limit > 0:
        used, limit = (num(team.get("used")) or 0) / 100, team_limit
    else:
        used, limit = personal_used, personal_limit

    parts = []
    if membership:
        plan = membership.lower().removeprefix("unified_")
        parts.append(f"Cursor {PLAN_NAMES.get(plan, membership)}")
    if limit > 0:
        windows.append(window("on-demand", "On-demand", used=used, limit=limit, reset_at=spend_reset, currency="USD"))
    elif used > 0:
        parts.append(f"{money(used)} on-demand")
    return ok(windows, detail=" · ".join(parts) or None)


def fetch(ctx: Context) -> dict[str, Any] | None:
    pasted = ctx.cookie(COOKIE_DOMAINS, SESSION_COOKIES)
    if pasted:
        try:
            return read_usage(ctx, pasted, None)
        except Rejected:
            return unauthenticated("cursor.com rejected the session cookie; paste a fresh one")

    found = False
    stored = stored_session(ctx)
    if stored:
        found = True
        try:
            return read_usage(ctx, stored, None)
        except Rejected:
            pass

    expired = False
    tokens = (
        app_token(ctx.config_home / "Cursor" / "User" / "globalStorage" / "state.vscdb"),
        agent_token(ctx, ctx.config_home / "cursor" / "auth.json"),
    )
    for token in tokens:
        if not token:
            continue
        found = True
        cookie = session_cookie(ctx, token)
        if cookie is None:
            expired = True
            continue
        try:
            user_id = jwt_user_id(jwt_payload(token) or {})
            return read_usage(ctx, cookie, user_id.lower() if user_id else None)
        except Rejected:
            expired = True

    if not found:
        return None
    if expired:
        return unauthenticated("Cursor login expired; open Cursor or run cursor-agent login")
    return unauthenticated("cursor.com rejected the stored session; sign in to Cursor")
