# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's clinepass.ts and ClinePassSettingsReader.swift (https://github.com/steipete/CodexBar, MIT).
"""ClinePass: the subscription's five-hour, weekly, and monthly limits.

An API key wins; otherwise the session `cline auth` left in Cline's own
providers.json is reused (read-only, never refreshed): its OAuth access token
is sent as a `workos:` bearer, as Cline itself does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ._sdk import Context, dig, error, failure, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "clinepass",
    "name": "ClinePass",
    "shortName": "CL",
    "symbol": "clinepass-symbolic.svg",
    "url": "https://app.cline.bot/dashboard/subscription?personal=true",
    "defaultDetail": "Add a Cline API key or run cline auth to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or CLINE_API_KEY / CLINEPASS_API_KEY, or sign in with `cline auth` "
             "(~/.cline/data/settings/providers.json)",
    "source": "GET https://api.cline.bot/api/v1/users/me/plan/usage-limits",
    "values": "5-hour, weekly, and monthly subscription limits (percent used)",
    "icon": {"from": "Lobe Icons cline.svg", "license": "MIT", "mark": "Cline logo", "owner": "Cline Bot Inc."},
}

USAGE_URL = "https://api.cline.bot/api/v1/users/me/plan/usage-limits"
# The limit types the endpoint reports, shortest first, with their lengths.
LIMITS = (("five_hour", 300, None), ("weekly", 10080, None), ("monthly", 43200, "Month"))


def settings_path(ctx: Context) -> Path:
    """Cline's providers.json, following Cline's own path overrides."""
    file = ctx.setting("clineSettingsPath", ("CLINE_PROVIDER_SETTINGS_PATH",))
    if file:
        return ctx.path(file)
    data_dir = ctx.env.get("CLINE_DATA_DIR", "").strip()
    if data_dir:
        return ctx.path(data_dir) / "settings" / "providers.json"
    cline_dir = ctx.env.get("CLINE_DIR", "").strip()
    base = ctx.path(cline_dir) if cline_dir else ctx.home / ".cline"
    return base / "data" / "settings" / "providers.json"


def session_token(ctx: Context) -> str | None:
    """The `cline auth` credential, in Cline's getApiKey order."""
    settings = dig(ctx.read_json(settings_path(ctx)), "providers", "cline", "settings")
    if not isinstance(settings, dict):
        return None
    auth = settings.get("auth") if isinstance(settings.get("auth"), dict) else {}
    access = auth.get("accessToken")
    if isinstance(access, str) and access.strip():
        access = access.strip()
        return access if access.startswith("workos:") else f"workos:{access}"
    for candidate in (settings.get("apiKey"), auth.get("apiKey")):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("CLINE_API_KEY", "CLINEPASS_API_KEY")) or session_token(ctx)
    if not token:
        return None
    response = ctx.get(USAGE_URL, bearer=token, timeout=15)
    if response.status in (401, 403):
        return unauthenticated("ClinePass rejected the credential; check the API key or run cline auth")
    if not response.ok:
        return failure(response, "ClinePass usage request")
    payload = response.data
    if not isinstance(payload, dict) or payload.get("success") is not True:
        return error("ClinePass answered without usage limits")
    limits = dig(payload, "data", "limits")
    if not isinstance(limits, list):
        return error("ClinePass answered without usage limits")

    by_type = {item.get("type"): item for item in limits if isinstance(item, dict)}
    windows = []
    for kind, minutes, label in LIMITS:
        item = by_type.get(kind)
        if item is None or num(item.get("percentUsed"), allow_negative=True) is None:
            continue
        windows.append(window(kind, label or period_label(minutes), used_percent=item.get("percentUsed"),
                              reset_at=item.get("resetsAt")))
    return ok(windows)
