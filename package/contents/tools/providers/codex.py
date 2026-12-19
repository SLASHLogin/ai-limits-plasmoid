# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Codex (ChatGPT): 5h, 7d, and Codex Spark usage windows via local Codex OAuth.

Reads ~/.codex/auth.json ($CODEX_HOME) and CLIProxyAPI's codex-*.json OAuth
copies, newest first. Refreshes expired tokens in place so hardlinked proxy
files stay in sync without breaking their inode.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ._sdk import Context, error, num, ok, rate_limited, unauthenticated, unknown, window

SPEC = {
    "id": "codex",
    "name": "ChatGPT",
    "shortName": "C",
    "symbol": "codex-symbolic.svg",
    "url": "https://chatgpt.com/settings/usage",
    "defaultDetail": "Sign in to Codex CLI to read usage",
    "auth": "oauth",
    "setup": "Sign in with the Codex CLI (~/.codex/auth.json)",
    "source": "GET https://chatgpt.com/backend-api/wham/usage",
    "values": "5h, 7d, and Codex Spark windows when returned",
    "alwaysShow": True,
    "order": 0,
    "icon": {
        "from": "OpenAI Blossom, from OpenAI's brand asset archive",
        "license": "OpenAI brand guidelines (not an open-source license)",
        "mark": "OpenAI Blossom",
        "owner": "OpenAI",
    },
}

CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
REFRESH_URL = "https://auth.openai.com/oauth/token"


def auth_path(ctx: Context) -> Path:
    base = ctx.env.get("CODEX_HOME", "").strip()
    return (ctx.path(base) if base else ctx.home / ".codex") / "auth.json"


def proxy_auth_paths(ctx: Context) -> list[Path]:
    """Codex logins kept by CLIProxyAPI, as a fallback for a stale Codex file."""
    directories = (
        ctx.home / ".cli-proxy-api",
        ctx.data_home / "EasyCLIProxyAPI" / "oauth",
    )
    paths: list[Path] = []
    for directory in directories:
        try:
            candidates = sorted(directory.glob("codex-*.json"))
        except OSError:
            continue
        for candidate in candidates:
            if candidate.is_file() and candidate not in paths:
                paths.append(candidate)
    return paths


def auth_paths(ctx: Context) -> list[Path]:
    """Every local Codex login, the most recently written one first."""
    paths: list[Path] = []
    primary = auth_path(ctx)
    if primary.is_file():
        paths.append(primary)
    for candidate in proxy_auth_paths(ctx):
        if candidate not in paths:
            paths.append(candidate)

    def written(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(paths, key=written, reverse=True)


def extract_tokens(auth: dict[str, Any]) -> dict[str, Any] | None:
    """The token record in either layout: Codex CLI nests it under 'tokens',
    CLIProxyAPI keeps it at the top level of the same file."""
    nested = auth.get("tokens")
    if isinstance(nested, dict):
        return nested
    if isinstance(auth.get("access_token"), str):
        return auth
    return None


def refresh_token_at(ctx: Context, auth: dict[str, Any], refresh_token: str, path: Path) -> str | None:
    response = ctx.post(
        REFRESH_URL,
        form={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": refresh_token,
        },
    )
    payload = response.data
    if response.error or not response.ok or not isinstance(payload, dict):
        return None
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return None

    tokens = extract_tokens(auth)
    if tokens is None:
        return None
    tokens["access_token"] = access_token
    for key in ("refresh_token", "id_token"):
        if isinstance(payload.get(key), str) and payload[key]:
            tokens[key] = payload[key]
    ctx.write_in_place(path, json.dumps(auth, separators=(",", ":")))
    return access_token


def _used_percent(item: dict[str, Any]) -> float | None:
    for key in ("usedPercentage", "used_percentage", "used_percent"):
        value = num(item.get(key))
        if value is not None and value <= 100:
            return float(value)
    return None


def parse_window(raw: Any, slot: str, default_label: str, headers: dict[str, str]) -> dict[str, Any] | None:
    item = dict(raw) if isinstance(raw, dict) else {}
    used_pct = _used_percent(item)
    if used_pct is None:
        header_name = "x-codex-primary-used-percent" if slot == "primary" else "x-codex-secondary-used-percent"
        lowered = {k.lower(): v for k, v in headers.items()}
        header_value = num(lowered.get(header_name))
        if header_value is not None and header_value <= 100:
            used_pct = float(header_value)

    duration = num(item.get("limit_window_seconds"))
    label = item.get("label")
    if not isinstance(label, str) or not label.strip():
        if duration is not None:
            label = "5h" if duration <= 24 * 60 * 60 else "7d"
        else:
            label = default_label

    win_id = str(item.get("id") or slot)
    reset_at = item.get("resetAt") if isinstance(item.get("resetAt"), str) else item.get("reset_at")
    minutes = duration / 60 if duration else None
    if used_pct is not None:
        return window(win_id, label, used_percent=used_pct, reset_at=reset_at, minutes=minutes)
    return window(
        win_id,
        label,
        used=item.get("used"),
        remaining=item.get("remaining"),
        limit=item.get("limit"),
        reset_at=reset_at,
        unit=item.get("unit"),
        minutes=minutes,
    )


def fetch_at(ctx: Context, path: Path) -> dict[str, Any]:
    auth = ctx.read_json(path)
    if not isinstance(auth, dict):
        return unauthenticated("Codex login not found")
    tokens = extract_tokens(auth)
    if tokens is None or not isinstance(tokens.get("access_token"), str):
        return unauthenticated("Sign in to Codex CLI with ChatGPT")

    access_token = tokens["access_token"]
    account_id = tokens.get("account_id") if isinstance(tokens.get("account_id"), str) else ""
    headers: dict[str, str] = {}
    if account_id:
        headers["ChatGPT-Account-Id"] = account_id

    response = ctx.get(USAGE_URL, bearer=access_token, headers=headers)
    if response.status in (401, 403) and isinstance(tokens.get("refresh_token"), str):
        refreshed = refresh_token_at(ctx, auth, tokens["refresh_token"], path)
        if refreshed:
            response = ctx.get(USAGE_URL, bearer=refreshed, headers=headers)

    if response.error:
        return error("Codex usage request failed")
    if response.status == 429:
        return rate_limited("Codex usage endpoint is rate-limited")
    if response.status in (401, 403):
        return unauthenticated("Codex login expired; sign in again")
    payload = response.data
    if not response.ok or not isinstance(payload, dict):
        return error(f"Codex usage request failed ({response.status})")

    rate_limit = payload.get("rate_limit")
    if not isinstance(rate_limit, dict):
        return unknown("Codex returned no rate-limit windows")

    windows: list[dict[str, Any]] = []
    for slot, fallback_label in (("primary_window", "5h"), ("secondary_window", "7d")):
        item = parse_window(rate_limit.get(slot), slot, fallback_label.removesuffix("_window"), response.headers)
        if item:
            windows.append(item)

    # Codex can expose model-specific Spark windows alongside the normal pair.
    additional = payload.get("additional_rate_limits")
    if isinstance(additional, list):
        for entry in additional:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("limit_name", entry.get("metered_feature", "")))
            if "spark" not in name.lower() or not isinstance(entry.get("rate_limit"), dict):
                continue
            spark = entry["rate_limit"]
            for slot, fallback_label in (("primary_window", "Spark 5h"), ("secondary_window", "Spark 7d")):
                raw_window = spark.get(slot)
                if isinstance(raw_window, dict):
                    raw_window = dict(raw_window)
                    raw_window.setdefault("label", fallback_label)
                item = parse_window(raw_window, slot, fallback_label, {})
                if item:
                    item["id"] = "spark-" + item["id"]
                    windows.append(item)

    detail = payload.get("plan_type")
    if not isinstance(detail, str) or not detail:
        detail = "Codex rate limits"
    credits = payload.get("rate_limit_reset_credits")
    available = num(credits.get("available_count")) if isinstance(credits, dict) else None
    if available is not None:
        detail = f"{detail} · {int(available)} reset credits"
    return ok(windows, detail=detail)


def fetch(ctx: Context) -> dict[str, Any]:
    """Try each local login, since a stale Codex file must not hide a live one."""
    record: dict[str, Any] | None = None
    for path in auth_paths(ctx):
        record = fetch_at(ctx, path)
        if record["state"] != "unauthenticated":
            return record
    if record is not None:
        return record
    return unauthenticated("Codex login not found")
