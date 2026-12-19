# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Claude Code: 5h, 7d, and per-model weekly windows from Claude's OAuth usage endpoint.

Uses the local OAuth login stored by Claude Code (~/.claude/.credentials.json
or $CLAUDE_CONFIG_DIR), rotating refresh tokens under an advisory lock so
concurrent refreshes cannot drop a rotation. Falls back to the status-line
bridge's cached values (claude-limits.json), labelled stale with their age.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._sdk import Context, Response, error, num, ok, rate_limited, unauthenticated, unknown, window

SPEC = {
    "id": "claude",
    "name": "Claude Code",
    "shortName": "A",
    "symbol": "claude-symbolic.svg",
    "url": "https://claude.ai/settings/usage",
    "defaultDetail": "Configure the Claude Code status-line bridge",
    "auth": "oauth",
    "setup": "Sign in with Claude Code (~/.claude/.credentials.json), or status-line bridge",
    "source": "GET https://api.anthropic.com/api/oauth/usage (with status-line cache fallback)",
    "values": "5h, 7d, and per-model weekly windows (Opus 7d, Sonnet 7d) with reset times",
    "alwaysShow": True,
    "order": 1,
    "icon": {
        "from": "[Lobe Icons](https://github.com/lobehub/lobe-icons), `@lobehub/icons-static-svg`",
        "license": "MIT",
        "mark": "Claude mark",
        "owner": "Anthropic",
    },
}

CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
OAUTH_BETA = "oauth-2025-04-20"
DEFAULT_SCOPE = "user:inference user:profile"
# Claude reports one session window plus a weekly window per capped model.
WINDOWS = (
    ("five_hour", "5h"),
    ("seven_day", "7d"),
    ("seven_day_opus", "Opus 7d"),
    ("seven_day_sonnet", "Sonnet 7d"),
)


def credentials_path(ctx: Context) -> Path:
    base = ctx.env.get("CLAUDE_CONFIG_DIR", "").strip()
    return (ctx.path(base) if base else ctx.home / ".claude") / ".credentials.json"


def oauth_record(record: Any) -> dict[str, Any] | None:
    if not isinstance(record, dict):
        return None
    oauth = record.get("claudeAiOauth")
    return oauth if isinstance(oauth, dict) else None


def token_expired(oauth: dict[str, Any], now_ms: float) -> bool:
    # Refresh a minute early so a slow request cannot land after expiry.
    expires_at = num(oauth.get("expiresAt"))
    if expires_at is None:
        return False
    return expires_at - 60_000 <= now_ms


def store_tokens(
    ctx: Context, path: Path, record: dict[str, Any], oauth: dict[str, Any], payload: dict[str, Any]
) -> None:
    """Persist a rotated login atomically (0600) where Claude Code expects it."""
    now_ms = int(ctx.now().timestamp() * 1000)
    updated = dict(oauth)
    updated["accessToken"] = payload["access_token"]
    expires_in = num(payload.get("expires_in"))
    if expires_in is not None:
        updated["expiresAt"] = now_ms + int(expires_in) * 1000
    refresh_expires_in = num(payload.get("refresh_token_expires_in"))
    if refresh_expires_in is not None:
        updated["refreshTokenExpiresAt"] = now_ms + int(refresh_expires_in) * 1000
    rotated = payload.get("refresh_token")
    if isinstance(rotated, str) and rotated:
        updated["refreshToken"] = rotated
    scope = payload.get("scope")
    if isinstance(scope, str) and scope:
        updated["scopes"] = scope.split()
    merged = dict(record)
    merged["claudeAiOauth"] = updated
    ctx.write_private(path, json.dumps(merged, separators=(",", ":")))


def access_token(ctx: Context, stale_token: str | None = None) -> tuple[str | None, str]:
    """Return a usable Claude token, refreshing the stored login when needed."""
    injected = ctx.env.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip()
    if injected:
        return injected, ""

    path = credentials_path(ctx)
    now_ms = ctx.now().timestamp() * 1000
    oauth = oauth_record(ctx.read_json(path))
    if oauth is None:
        return None, "Sign in with Claude Code to read usage"
    token = oauth.get("accessToken")
    if (
        stale_token is None
        and isinstance(token, str)
        and token
        and not token_expired(oauth, now_ms)
    ):
        return token, ""

    # Anthropic rotates the refresh token on every exchange, so this
    # read-modify-write is serialized: dropping a rotation would sign the user
    # out of Claude Code itself.
    lock_path = path.with_name(path.name + ".limit-widget.lock")
    try:
        with ctx.file_lock(lock_path):
            record = ctx.read_json(path)
            oauth = oauth_record(record)
            if oauth is None:
                return None, "Sign in with Claude Code to read usage"
            # Claude Code may have refreshed while this process waited.
            token = oauth.get("accessToken")
            if (
                isinstance(token, str)
                and token
                and token != stale_token
                and not token_expired(oauth, ctx.now().timestamp() * 1000)
            ):
                return token, ""

            refresh_token = oauth.get("refreshToken")
            if not isinstance(refresh_token, str) or not refresh_token:
                return None, "Claude Code login expired; run claude to sign in again"
            scopes = [item for item in oauth.get("scopes", []) if isinstance(item, str)]
            response = ctx.post(
                TOKEN_URL,
                json_body={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": CLIENT_ID,
                    "scope": " ".join(scopes) or DEFAULT_SCOPE,
                },
            )
            payload = response.data
            if (
                response.error
                or not response.ok
                or not isinstance(payload, dict)
                or not isinstance(payload.get("access_token"), str)
                or not payload["access_token"]
            ):
                return None, "Claude Code login expired; run claude to sign in again"
            store_tokens(ctx, path, record if isinstance(record, dict) else {}, oauth, payload)
            return payload["access_token"], ""
    except OSError:
        return None, "Could not read the Claude Code login"


def usage_request(ctx: Context, token: str) -> Response:
    return ctx.get(
        USAGE_URL,
        bearer=token,
        headers={"anthropic-beta": OAUTH_BETA},
    )


def parse_window(raw: Any, key: str, label: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    used = num(raw.get("utilization"))
    if used is None or used > 100:
        return None
    reset_at = raw.get("resets_at")
    return window(
        key,
        label,
        used_percent=used,
        reset_at=reset_at if isinstance(reset_at, str) else None,
    )


def live_source(ctx: Context) -> dict[str, Any]:
    """Read the same usage endpoint Claude Code's own /usage command reads."""
    oauth = oauth_record(ctx.read_json(credentials_path(ctx))) or {}
    token, detail = access_token(ctx)
    if token is None:
        return unauthenticated(detail)

    response = usage_request(ctx, token)
    if response.status in (401, 403):
        token, detail = access_token(ctx, stale_token=token)
        if token is None:
            return unauthenticated(detail)
        response = usage_request(ctx, token)

    if response.error:
        return error("Claude usage request failed")
    if response.status == 429:
        return rate_limited("Claude usage endpoint is rate-limited")
    if response.status in (401, 403):
        return unauthenticated("Claude Code login expired; run claude to sign in again")
    payload = response.data
    if not response.ok or not isinstance(payload, dict):
        return error(f"Claude usage request failed ({response.status})")

    windows = [item for key, label in WINDOWS if (item := parse_window(payload.get(key), key, label))]
    if not windows:
        return unknown("Claude returned no rate-limit windows")

    plan = oauth.get("subscriptionType")
    detail = f"Claude {plan.capitalize()}" if isinstance(plan, str) and plan else "Claude subscription windows"
    return ok(windows, detail=detail)


def age_suffix(fetched_at: Any, now: datetime) -> str:
    if not isinstance(fetched_at, str):
        return ""
    try:
        moment = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    seconds = (now.astimezone(timezone.utc) - moment).total_seconds()
    if seconds < 90 * 60:
        return f" · {max(1, round(seconds / 60))} min old"
    if seconds < 36 * 60 * 60:
        return f" · {round(seconds / 3600)} h old"
    return f" · {round(seconds / 86400)} days old"


def cache_source(ctx: Context) -> dict[str, Any] | None:
    """Last values the status-line bridge saw, reported as explicitly stale."""
    payload = ctx.read_json(ctx.config_home / "limit-widget" / "claude-limits.json")
    if not isinstance(payload, dict):
        return None
    providers = payload.get("providers", payload)
    record: Any = None
    if isinstance(providers, dict):
        record = providers.get("claude")
    elif isinstance(providers, list):
        record = next((item for item in providers if isinstance(item, dict) and item.get("id") == "claude"), None)
    if not isinstance(record, dict) or not record.get("windows"):
        return None
    result = dict(record)
    result["state"] = "stale"
    result["detail"] = "Claude Code status-line cache" + age_suffix(result.get("fetchedAt"), ctx.now())
    return result


def fetch(ctx: Context) -> dict[str, Any]:
    live = live_source(ctx)
    if live["state"] == "ok":
        return live
    return cache_source(ctx) or live
