# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's gitkraken.ts (https://github.com/steipete/CodexBar, MIT).
"""GitKraken AI: weekly AI credits, personal and the organization's pool.

Uses a GitKraken account session token copied from the browser (the value
after "Bearer " on gitkraken.dev's usage request); there is no OAuth flow.
An optional organization ID scopes the request with gk-org-id. A limit of -1
means unlimited and 0 means no allowance: neither becomes a meter. The shared
pool includes your shared usage, which is not added to the personal figure.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._sdk import Context, dig, error, failure, iso, ok, unauthenticated, window

SPEC = {
    "id": "gitkraken",
    "name": "GitKraken AI",
    "shortName": "G",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://gitkraken.dev/account#ai-usage",
    "defaultDetail": "Add a GitKraken access token to read AI usage",
    "auth": "api",
    "setup": "apiKey (session access token from gitkraken.dev) and optional orgId in providers.json, or GITKRAKEN_API_TOKEN and GITKRAKEN_ORG_ID",
    "source": "GET https://api.gitkraken.dev/v1/ai-tasks/usage",
    "values": "Weekly AI credits, personal and the organization's shared pool",
    "icon": None,
}

USAGE_URL = "https://api.gitkraken.dev/v1/ai-tasks/usage"
UNRECOGNIZED = "GitKraken returned an unrecognized usage response"
PRINTABLE = re.compile(r"[\x21-\x7e]+")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")


def _quota(value: Any) -> tuple[float, float] | None:
    if not isinstance(value, dict):
        return None
    used, limit = value.get("used"), value.get("limit")
    for item in (used, limit):
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
            return None
    if used < 0 or (limit < 0 and limit != -1):
        return None
    return used, limit


def _describe(quota: tuple[float, float]) -> str | None:
    if quota[1] > 0:
        return None
    return "Unlimited" if quota[1] == -1 else "No allowance"


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("GITKRAKEN_API_TOKEN",))
    if not token:
        return None
    if len(token) > 16384 or not PRINTABLE.fullmatch(token):
        return unauthenticated("Invalid GitKraken token; paste only the value after Bearer")
    organization = ctx.setting("orgId", ("GITKRAKEN_ORG_ID",))
    headers = {"Client-Name": "AI Limits", "Client-Version": "1.0"}
    if isinstance(organization, str) and organization:
        if len(organization) > 256 or not PRINTABLE.fullmatch(organization):
            return error("Invalid GitKraken organization ID; enter one ID without spaces")
        headers["gk-org-id"] = organization

    response = ctx.get(USAGE_URL, bearer=token, headers=headers)
    if response.status == 401:
        return unauthenticated("GitKraken access token expired or was rejected")
    if not response.ok:
        return failure(response, "GitKraken usage request")
    body = response.data
    data = dig(body, "data")
    personal = _quota(data)
    if not isinstance(body, dict) or body.get("error") is not None or personal is None:
        return error(UNRECOGNIZED)
    resets = data.get("resetsOn")
    if not isinstance(resets, str) or not TIMESTAMP.fullmatch(resets) or iso(resets) is None:
        return error(UNRECOGNIZED)
    pool = _quota(data.get("organization"))

    windows = []
    if personal[1] > 0:
        windows.append(window("personal", "7d", used=personal[0], limit=personal[1], reset_at=resets))
    if pool and pool[1] > 0:
        windows.append(window("pool", "Org 7d", used=pool[0], limit=pool[1], reset_at=resets))
    detail = _describe(personal)
    if detail:
        detail = f"{personal[0]:,g} credits used · {detail}"
    return ok(windows, detail=detail)
