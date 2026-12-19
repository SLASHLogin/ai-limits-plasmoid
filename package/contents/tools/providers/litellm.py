# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's litellm.ts (https://github.com/steipete/CodexBar, MIT).
"""LiteLLM: a virtual key's personal and team budgets on a self-hosted proxy.

/key/info names the key's user and team; /user/info (or /team/info for a
team-only key) carries spend, max_budget and the next reset. Deployments that
deny those management routes may still answer a self-scoped spend report,
which gives month-to-date spend without a budget.
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import Context, dig, endpoint_url, error, failure, money, num, ok, period_label, strip_v1, window

SPEC = {
    "id": "litellm",
    "name": "LiteLLM",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://docs.litellm.ai/docs/proxy/users",
    "defaultDetail": "Add a LiteLLM virtual key and baseUrl to read budgets",
    "auth": "api",
    "setup": "apiKey and baseUrl in providers.json, or LITELLM_API_KEY and LITELLM_BASE_URL",
    "source": "GET {baseUrl}/key/info, /user/info, /team/info; spend report fallback",
    "values": "Personal and team budgets (USD) with reset; month-to-date spend",
    "icon": None,
}

UNAVAILABLE = (401, 403, 404)
DURATION = re.compile(r"^(\d{1,9})\s*(s|m|h|d|w|mo)$")
MINUTES = {"s": 1 / 60, "m": 1, "h": 60, "d": 1440, "w": 10080}


def duration_label(value: Any) -> str | None:
    match = DURATION.match(value.strip().lower()) if isinstance(value, str) else None
    if not match:
        return None
    count, unit = int(match.group(1)), match.group(2)
    if count <= 0:
        return None
    if unit == "mo":
        return "Month" if count == 1 else f"{count}mo"
    return period_label(count * MINUTES[unit])


def text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def budget_window(id: str, prefix: str, info: Any) -> dict[str, Any] | None:
    if not isinstance(info, dict):
        return None
    limit = num(info.get("max_budget"))
    if limit is None or limit <= 0:
        return None
    period = duration_label(info.get("budget_duration"))
    label = " ".join(part for part in (prefix, period) if part) or "Budget"
    # A budget without its spend is unknown, not untouched: no window.
    return window(id, label, used=num(info.get("spend")), limit=limit, reset_at=info.get("budget_reset_at"), currency="USD")


def member(rows: Any, user_id: str, team_id: str) -> dict[str, Any] | None:
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and text(row.get("user_id")) == user_id and row.get("team_id") in (None, team_id):
            return row
    return None


def spend_report(ctx: Context, base: str, token: str) -> dict[str, Any]:
    today = ctx.now().date()
    params = {"start_date": today.replace(day=1).isoformat(), "end_date": today.isoformat()}
    scope, response = "key", ctx.get(f"{base}/key/spend/report", bearer=token, params=params)
    if response.status in UNAVAILABLE:
        scope, response = "user", ctx.get(f"{base}/user/spend/report", bearer=token, params=params)
    if not response.ok:
        return failure(response, "LiteLLM spend report")
    rows = response.data
    if not isinstance(rows, list) or not rows:
        return error("LiteLLM answered with an empty spend report")
    total = 0.0
    for row in rows:
        cost = num(dig(row, "total_cost"))
        if cost is None:
            return error("LiteLLM spend report has an invalid total_cost")
        total += cost
    return ok(detail=f"{money(total)} {scope} spend this month")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("LITELLM_API_KEY",))
    if not token:
        return None
    raw = ctx.setting("baseUrl", ("LITELLM_BASE_URL",))
    if not raw:
        return error("Set baseUrl to your LiteLLM proxy in providers.json")
    base = endpoint_url(raw, http="private")
    if base is None:
        return error("LiteLLM baseUrl must be HTTPS (HTTP only on a private network)")
    base = strip_v1(base)

    key_response = ctx.get(f"{base}/key/info", bearer=token)
    if key_response.status in UNAVAILABLE:
        return spend_report(ctx, base, token)
    if not key_response.ok:
        return failure(key_response, "LiteLLM key request")
    key = dig(key_response.data, "info")
    if not isinstance(key, dict):
        return error("LiteLLM answered /key/info without key data")
    user_id, team_id = text(key.get("user_id")), text(key.get("team_id"))
    if not user_id and not team_id:
        return error("LiteLLM key has neither a user nor a team")

    personal = team = None
    spend = None
    if user_id:
        response = ctx.get(f"{base}/user/info", bearer=token, params={"user_id": user_id})
        if not response.ok:
            return failure(response, "LiteLLM user request")
        root = response.data if isinstance(response.data, dict) else {}
        user = root.get("user_info")
        if not isinstance(user, dict):
            return error("LiteLLM answered /user/info without user data")
        answered = text(user.get("user_id")) or text(root.get("user_id"))
        if answered is not None and answered != user_id:
            return error("LiteLLM user did not match the key")
        personal = budget_window("personal", "", user)
        spend = num(user.get("spend"))
        raw_teams = root.get("teams")
        teams = [item for item in (raw_teams if isinstance(raw_teams, list) else []) if isinstance(item, dict)]
        team_info = next((item for item in teams if text(item.get("team_id")) == team_id), None) if team_id else None
        team = budget_window("team", "Team", team_info)
        if team_id and personal is None:
            personal = member_budget(ctx, base, token, user_id, team_id, team_info)
    else:
        response = ctx.get(f"{base}/team/info", bearer=token, params={"team_id": team_id})
        if not response.ok:
            return failure(response, "LiteLLM team request")
        root = response.data if isinstance(response.data, dict) else {}
        info = root.get("team_info")
        answered = text(dig(info, "team_id")) or text(root.get("team_id"))
        if answered is not None and answered != team_id:
            return error("LiteLLM team did not match the key")
        team = budget_window("team", "Team", info)
        spend = num(dig(info, "spend"))

    detail = None
    if personal is None and team is None and spend is not None:
        detail = f"{money(spend)} spent"
    return ok([personal, team], detail=detail, source_url=f"{base}/ui")


def member_budget(ctx: Context, base: str, token: str, user_id: str, team_id: str, team_info: Any) -> dict[str, Any] | None:
    """The member's own budget within the key's team, paired with team-scoped spend.

    Best effort: unavailable or mismatched membership data leaves it out. User-wide
    spend is never compared with a team-member limit.
    """
    mine = member(dig(team_info, "team_memberships"), user_id, team_id)
    table = dig(mine, "litellm_budget_table") if isinstance(dig(mine, "litellm_budget_table"), dict) else {}
    spend = num(dig(mine, "spend"))
    if num(table.get("max_budget")) is None or spend is None:
        response = ctx.get(f"{base}/team/info", bearer=token, params={"team_id": team_id})
        root = response.data if response.ok and isinstance(response.data, dict) else {}
        info = root.get("team_info") if isinstance(root.get("team_info"), dict) else {}
        answered = text(info.get("team_id")) or text(root.get("team_id"))
        if answered is not None and answered != team_id:
            return None
        fallback = member(info.get("team_memberships", root.get("team_memberships")), user_id, team_id)
        if table.get("max_budget") is None:
            table = dig(fallback, "litellm_budget_table")
            if not isinstance(table, dict) or table.get("max_budget") is None:
                table = info.get("team_member_budget_table")
            table = table if isinstance(table, dict) else {}
        if spend is None:
            spend = num(dig(fallback, "spend"))
    limit = num(table.get("max_budget"))
    if limit is None or limit <= 0 or spend is None:
        return None
    return budget_window("personal", "", {"spend": spend, "max_budget": limit, "budget_reset_at": table.get("budget_reset_at"), "budget_duration": table.get("budget_duration")})

