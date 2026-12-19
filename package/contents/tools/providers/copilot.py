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
    "setup": "Sign in with the GitHub CLI (gh auth login); optionally pin an account with user in providers.json",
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


def _pinned_user(ctx: Context) -> str | None:
    """The GitHub account Copilot usage is read from, pinned in providers.json.

    gh answers for its active account, so `gh auth switch` would otherwise move
    the row to an account that may have no Copilot at all. Pin one with
    {"providers": {"copilot": {"user": "octocat"}}}; it must be logged in to gh.
    """
    raw = ctx.setting("user")
    return raw if isinstance(raw, str) and raw else None


def fetch(ctx: Context) -> dict[str, Any]:
    if not ctx.which("gh"):
        return unauthenticated("GitHub CLI (gh) is not installed")
    user = _pinned_user(ctx)
    env: dict[str, str] | None = None
    if user:
        # The pinned account's token goes to gh through its environment,
        # so gh's active account is left alone.
        token = ctx.run(["gh", "auth", "token", "--user", user], timeout=TIMEOUT_SECONDS)
        if token is None:
            return error("GitHub usage request timed out")
        if token.returncode != 0 or not token.stdout.strip():
            return unauthenticated(f"Run gh auth login for {user} to read Copilot usage")
        env = dict(ctx.env)
        env["GH_TOKEN"] = token.stdout.strip()
    completed = ctx.run(["gh", "api", "copilot_internal/user"], timeout=TIMEOUT_SECONDS, env=env)
    if completed is None:
        return error("GitHub usage request timed out")
    if completed.returncode != 0:
        account = f" for {user}" if user else ""
        return unauthenticated(f"Run gh auth login{account} to read Copilot usage")
    try:
        payload = json.loads(completed.stdout)
    except (ValueError, TypeError):
        return error("GitHub returned invalid Copilot usage data")

    quota = dig(payload, "quota_snapshots", "premium_interactions")
    if not isinstance(quota, dict):
        if isinstance(payload, dict) and payload.get("access_type_sku") == "no_access":
            login = payload.get("login")
            account = f"GitHub account {login}" if isinstance(login, str) and login else "This GitHub account"
            return unknown(f"{account} has no Copilot access")
        return unknown("GitHub returned no premium-request quota")
    if quota.get("unlimited") is True:
        return ok(detail="Premium interactions unlimited")

    remaining = num(quota.get("remaining"), allow_negative=True)
    limit = num(quota.get("entitlement"))
    if remaining is None or limit is None or limit <= 0:
        return unknown("GitHub returned no finite premium-request quota")
    # Spending past the allowance with overage permitted makes GitHub report a
    # negative balance. That is an exhausted allowance, so it shows as 0 left.
    remaining = max(0, remaining)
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
