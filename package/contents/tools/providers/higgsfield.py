# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's higgsfield.ts and HiggsfieldSession.swift (https://github.com/steipete/CodexBar, MIT).
"""Higgsfield: plan credits left in the workspace selected in the Higgsfield CLI.

Reads the CLI's own session: the bearer access token and its expiry from
~/.config/higgsfield/credentials.json and the selected workspace_id from
config.json next to it. A workspaceId setting or HIGGSFIELD_WORKSPACE_ID
overrides the selection. The CLI owns renewal: the refresh token is never
used, and an expired session asks for `higgsfield auth login`. These are plan
credits, not the separate developer-API USD wallet; no limit or renewal date
is inferred.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from ._sdk import Context, balance, error, failure, forbidden, num, ok, unauthenticated

SPEC = {
    "id": "higgsfield",
    "name": "Higgsfield",
    "shortName": "H",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://higgsfield.ai/me/settings",
    "defaultDetail": "Sign in with the Higgsfield CLI to read credits",
    "auth": "cli",
    "setup": "higgsfield auth login, then higgsfield workspace set <id> (reads ~/.config/higgsfield); workspaceId in providers.json or HIGGSFIELD_WORKSPACE_ID overrides the workspace",
    "source": "GET https://fnf-api-gw.higgsfield.ai/fnf/developer/v2alpha/account/balance",
    "values": "Plan credits left in the selected workspace",
    "icon": None,
}

BALANCE_URL = "https://fnf-api-gw.higgsfield.ai/fnf/developer/v2alpha/account/balance"
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
SIGN_IN = "Run higgsfield auth login and select a workspace with higgsfield workspace set <id>"


def _directories(ctx: Context) -> list[Path]:
    seen: list[Path] = []
    for candidate in (ctx.config_home / "higgsfield", ctx.path("~/.config/higgsfield")):
        if candidate not in seen:
            seen.append(candidate)
    return seen


def fetch(ctx: Context) -> dict[str, Any] | None:
    directory = next((d for d in _directories(ctx) if (d / "credentials.json").is_file()), None)
    if directory is None:
        return None
    credentials = ctx.read_json(directory / "credentials.json")
    if not isinstance(credentials, dict):
        return unauthenticated(SIGN_IN)
    token = credentials.get("access_token")
    token_type = credentials.get("token_type")
    expires = num(credentials.get("expires_at"))
    if (not isinstance(token, str) or not token.strip() or any(c.isspace() for c in token.strip())
            or not isinstance(token_type, str) or token_type.lower() != "bearer"
            or expires is None or expires <= ctx.now().timestamp()):
        return unauthenticated(SIGN_IN)

    workspace = ctx.setting("workspaceId", ("HIGGSFIELD_WORKSPACE_ID",))
    if workspace is None:
        selection = ctx.read_json(directory / "config.json")
        workspace = selection.get("workspace_id") if isinstance(selection, dict) else None
    if not isinstance(workspace, str) or not UUID.fullmatch(workspace.strip()):
        return error("Select a Higgsfield workspace: higgsfield workspace set <id>")

    response = ctx.get(BALANCE_URL, bearer=token.strip(), headers={"hf-workspace-id": workspace.strip().lower()})
    if response.status == 401:
        return unauthenticated(SIGN_IN)
    if response.status == 403:
        return forbidden(SIGN_IN)
    if not response.ok:
        return failure(response, "Higgsfield balance request")
    body = response.data
    credits = body.get("credits") if isinstance(body, dict) else None
    try:
        finite = not isinstance(credits, bool) and isinstance(credits, (int, float)) and math.isfinite(float(credits))
    except OverflowError:
        finite = False
    if not finite or credits < 0:
        return error("Higgsfield returned an unrecognized balance response")
    plan = body.get("subscription_plan_type")
    detail = plan.strip().capitalize() if isinstance(plan, str) and plan.strip() else None
    return ok(balances=[balance("credits", "Credits", credits, unit="credits")], detail=detail)
