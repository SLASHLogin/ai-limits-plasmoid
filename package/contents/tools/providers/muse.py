# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's muse.js and MuseCredentials.swift (https://github.com/steipete/CodexBar, MIT).
"""Muse Code (Meta): the subscription's 5-hour and weekly windows.

The quota comes back from minting an inference key with the Muse CLI's
device-code login (a `dca:` token); the minted key itself is discarded. On
Linux the token is read from the CLI's file-backed login in
~/.config/muse/auth.json; a keyring-backed login cannot be read, so the row
asks for `TBH_CREDENTIAL_BACKEND=file muse login` or a pasted token.

Meta omits the windows while the 5-hour window is idle. The dev.meta.ai
quota of a team the user names (teamId) can then fill in, read with that
site's browser session, but only when the session belongs to the same
account and the team's plan matches the login's.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ._sdk import (Context, Response, dig, error, failure, forbidden, ok, period_label, rate_limited,
                   unauthenticated, window)

SPEC = {
    "id": "muse",
    "name": "Muse Code",
    "shortName": "M",
    "symbol": "muse-symbolic.svg",
    "url": "https://dev.meta.ai",
    "defaultDetail": "Sign in with `muse login` to read usage",
    "auth": "cli",
    "setup": "`TBH_CREDENTIAL_BACKEND=file muse login` (reads ~/.config/muse/auth.json or MUSE_AUTH_PATH), "
             "or accessToken (the dca: token) in providers.json; optional teamId plus a dev.meta.ai cookie "
             "for the team quota when the login omits it",
    "source": "POST https://api.meta.ai/muse-code/key; optional dev.meta.ai team subscription-quota",
    "values": "5-hour and weekly subscription windows",
    "icon": {"from": "Lobe Icons muse.svg", "license": "MIT", "mark": "Muse logo", "owner": "Meta Platforms, Inc."},
}

MINT_URL = "https://api.meta.ai/muse-code/key"
WEB = "https://dev.meta.ai"
MAX_RESET_SECONDS = 64092211200
NUMERIC = re.compile(r"^[0-9]+$")


class ParseFailure(Exception):
    pass


# --- the login ---------------------------------------------------------------


def login_token(ctx: Context) -> str | dict[str, Any] | None:
    """The device-code token, a record explaining an unreadable login, or None."""
    pasted = ctx.setting("accessToken")
    if isinstance(pasted, str) and pasted:
        return pasted
    override = str(ctx.env.get("MUSE_AUTH_PATH", "")).strip()
    path = ctx.path(override) if override else ctx.home / ".config/muse/auth.json"
    meta = dig(ctx.read_json(path), "providers", "meta")
    if not isinstance(meta, dict):
        return None
    token = meta.get("access_token").strip() if isinstance(meta.get("access_token"), str) else ""
    if token:
        return token
    mechanism = meta.get("mechanism")
    if isinstance(mechanism, str) and mechanism.strip().lower() == "oauth":
        # The CLI keeps this login in the system keyring, which the collector does not read.
        return unauthenticated("Muse login is in the keyring; run `TBH_CREDENTIAL_BACKEND=file muse login`")
    return None


# --- the mint response -------------------------------------------------------


def obj(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ParseFailure(field)
    return value


def number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value \
            or value in (float("inf"), float("-inf")):
        raise ParseFailure(field)
    return value


def text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ParseFailure(field)
    return value.strip() or None


def reset_seconds(value: Any) -> float | None:
    if value is None:
        return None
    seconds = number(value, "resets_at")
    # Out-of-range resets are dropped without discarding the window's percentage.
    return seconds if 0 < seconds <= MAX_RESET_SECONDS else None


def subscription_windows(usage: Any) -> list[dict[str, Any] | None]:
    usage = obj(usage, "subs_usage")
    current = obj(usage.get("window"), "missing subscription window")
    weekly = obj(usage.get("weekly"), "missing weekly window")
    minutes = round(number(current.get("window_duration_mins"), "window_duration_mins"))
    if minutes <= 0 or minutes > 2**53:
        raise ParseFailure("window_duration_mins")
    return [
        window("window", period_label(minutes), used_percent=number(current.get("used_percent"), "window.used_percent"),
               reset_at=reset_seconds(current.get("resets_at"))),
        window("weekly", period_label(10080), used_percent=number(weekly.get("used_percent"), "weekly.used_percent"),
               reset_at=reset_seconds(weekly.get("resets_at"))),
    ]


# --- the dev.meta.ai team quota --------------------------------------------------


def numeric_id(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = str(value)
    if isinstance(value, str) and NUMERIC.match(value.strip()):
        return value.strip()
    return None


def web_get(ctx: Context, cookie: str, path: str, forbidden_rejects: bool = True) -> dict[str, Any] | None:
    """The JSON object at path; None when the session is rejected, {} when unusable."""
    response: Response = ctx.get(f"{WEB}{path}", headers={"Cookie": cookie})
    if response.status == 401 or (response.status == 403 and forbidden_rejects):
        return None
    data = response.data if response.ok else None
    return data if isinstance(data, dict) else {}


def weighted(value: Any) -> float | None:
    if isinstance(value, str) and NUMERIC.match(value):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value < 0:
        return None
    return value


def parse_team_quota(quota: dict[str, Any], now: datetime) -> list[dict[str, Any] | None] | None:
    def percent(used: Any, limit: Any) -> float | None:
        u, total = weighted(used), weighted(limit)
        return None if u is None or total is None or total <= 0 else min(100.0, u / total * 100)

    def reset(value: Any) -> float | None:
        parsed = weighted(value)
        return None if parsed is None or parsed <= 0 or parsed > MAX_RESET_SECONDS else parsed

    now_s = now.timestamp()
    weekly_reset = reset(quota.get("weekly_resets_at"))
    weekly_percent = percent(quota.get("weekly_weighted_used"), quota.get("weekly_weighted_limit"))
    seconds = weighted(quota.get("window_duration_secs"))
    # A weekly quota without a future reset is stale: show nothing rather than an old reading.
    if weekly_percent is None or weekly_reset is None or weekly_reset <= now_s:
        return None
    if seconds is None or seconds != int(seconds) or seconds < 60 or seconds > 2**53:
        return None
    window_percent = percent(quota.get("window_weighted_used"), quota.get("window_weighted_limit"))
    if window_percent is None:
        return None
    raw_reset = quota.get("window_resets_at")
    window_reset = reset(raw_reset)
    if (raw_reset is not None and window_reset is None) or (raw_reset is None and window_percent != 0):
        return None
    # An idle 5-hour window has no reset; one whose reset has passed carries no usage forward.
    active = window_reset is not None and window_reset > now_s
    return [
        window("window", period_label(round(seconds / 60)), used_percent=window_percent if active else 0,
               reset_at=window_reset if active else None),
        window("weekly", period_label(10080), used_percent=weekly_percent, reset_at=weekly_reset),
    ]


def team_quota(ctx: Context, team_id: str, login_email: str | None, plan: str | None) -> list | None:
    cookie = ctx.cookie(["dev.meta.ai"], ["llama_dev_sess"])
    expected = (login_email or "").lower()
    if not cookie or not expected or not plan:
        return None
    me = web_get(ctx, cookie, "/api/auth/me")
    if me is None:
        return None
    web_email = me.get("email").strip().lower() if isinstance(me.get("email"), str) else ""
    user_id = None
    if not web_email:
        # A blank email is checked against the team's member list instead.
        user_id = numeric_id(me.get("userId"))
        if not user_id:
            return None
    elif web_email != expected:
        return None
    listing = web_get(ctx, cookie, "/api/portal/teams")
    if listing is None or not isinstance(listing.get("teams"), list):
        return None
    teams = [numeric_id(entry.get("team_id")) for entry in listing["teams"] if isinstance(entry, dict)]
    teams = [item for item in teams if item]
    team = team_id if team_id in teams else None
    if user_id:
        probe = team or (teams[0] if teams else None)
        if not probe:
            return None
        membership = web_get(ctx, cookie, f"/api/portal/teams/{probe}/members", forbidden_rejects=False)
        members = membership.get("members") if membership else None
        if not isinstance(members, list):
            return None
        own = next((m for m in members if isinstance(m, dict) and numeric_id(m.get("user_id")) == user_id), None)
        own_email = own.get("email") if own else None
        if not isinstance(own_email, str) or own_email.strip().lower() != expected:
            return None
    if not team:
        return None
    answer = web_get(ctx, cookie, f"/api/portal/teams/{team}/subscription-quota")
    quota = answer.get("subscription_quota") if answer else None
    if not isinstance(quota, dict):
        return None
    # The team's quota must be for the plan the CLI login reports.
    if not isinstance(quota.get("tier"), str) or quota["tier"].strip() != plan:
        return None
    return parse_team_quota(quota, ctx.now())


# --- fetch -------------------------------------------------------------------


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = login_token(ctx)
    if token is None or isinstance(token, dict):
        return token
    if not token.startswith("dca:"):
        return unauthenticated("Muse Code needs a device-code login; run `muse login` again")
    response = ctx.post(MINT_URL, json_body={}, bearer=token, headers={"x-api-version": "1.0.0"}, timeout=15)
    if response.status in (401, 403):
        return unauthenticated("Muse Code login was rejected; run `muse login` again")
    if response.status == 429:
        return rate_limited()
    if not response.ok:
        return failure(response, "Muse Code usage request")
    try:
        root = obj(response.data, "expected a response object")
        for key in ("require_payment", "is_subs_active"):
            if root.get(key) is not None and not isinstance(root.get(key), bool):
                raise ParseFailure(key)
        if root.get("require_payment") is True:
            return forbidden("Muse Code requires a payment method; finish billing at dev.meta.ai")
        if root.get("is_subs_active") is not True:
            return forbidden("No Muse Code subscription is active on this login")
        plan = text(root.get("subs_tier_name"), "subs_tier_name")
        login_email = text(root.get("user_email"), "user_email")
        if root.get("subs_usage") is not None:
            return ok(subscription_windows(root["subs_usage"]), detail=plan)
    except ParseFailure as reason:
        return error(f"Unexpected Muse Code usage response ({reason})")

    # The login answer omits quotas while the 5-hour window is idle.
    team_id = numeric_id(ctx.setting("teamId", default=ctx.setting("workspaceId")))
    windows = team_quota(ctx, team_id, login_email, plan) if team_id else None
    if windows:
        return ok(windows, detail=f"{plan} (team quota)" if plan else "Team quota")
    return ok([], detail=f"{plan}: no quota reported" if plan else "No quota reported")
