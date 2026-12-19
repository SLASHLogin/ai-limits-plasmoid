# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""GitHub Copilot: premium-interaction allowance via GitHub CLI (`gh`)."""

from __future__ import annotations

import json
from typing import Any

from ._sdk import Context, TIMEOUT_SECONDS, dig, error, num, ok, unauthenticated, unknown, window

SPEC = {
    "id": "copilot",
    "name": "GitHub Copilot",
    "shortName": "G",
    "symbol": "copilot-symbolic.svg",
    "url": "https://github.com/settings/copilot",
    "defaultDetail": "Sign in with GitHub CLI to read usage",
    "auth": "cli",
    "setup": "Sign in with the GitHub CLI (gh auth login)",
    "source": "gh api copilot_internal/user",
    "values": "Premium-interaction remaining / entitlement and monthly reset",
    "alwaysShow": True,
    "order": 2,
    "icon": {
        "from": "[Primer Octicons](https://github.com/primer/octicons), `mark-github-24`",
        "license": "MIT",
        "mark": "GitHub mark",
        "owner": "GitHub, Inc.",
    },
}


def fetch(ctx: Context) -> dict[str, Any]:
    if not ctx.which("gh"):
        return unauthenticated("GitHub CLI (gh) is not installed")
    completed = ctx.run(["gh", "api", "copilot_internal/user"], timeout=TIMEOUT_SECONDS)
    if completed is None:
        return error("GitHub usage request timed out")
    if completed.returncode != 0:
        return unauthenticated("Run gh auth login to read Copilot usage")
    try:
        payload = json.loads(completed.stdout)
    except (ValueError, TypeError):
        return error("GitHub returned invalid Copilot usage data")

    quota = dig(payload, "quota_snapshots", "premium_interactions")
    if not isinstance(quota, dict):
        return unknown("GitHub returned no premium-request quota")
    if quota.get("unlimited") is True:
        return ok(detail="Premium interactions unlimited")

    remaining = num(quota.get("remaining"))
    limit = num(quota.get("entitlement"))
    if remaining is None or limit is None or limit <= 0:
        return unknown("GitHub returned no finite premium-request quota")
    reset_at = payload.get("quota_reset_date_utc") or payload.get("quota_reset_date")
    item = window(
        "premium-interactions",
        "Premium",
        remaining=remaining,
        limit=limit,
        reset_at=reset_at,
        unit="count",
        period="month",
    )
    if item is None:
        return unknown("GitHub returned no finite premium-request quota")
    return ok([item], detail="Premium interactions")
