# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's opendesign.js (https://github.com/steipete/CodexBar, MIT).
"""OpenDesign: the current workspace's five-hour and weekly subscription windows.

Read with the website session (`__Secure-better-auth.session_token`) from
the API the dashboard uses on amr-api.open-design.ai: the current workspace,
then its coding-plan usage (with the workspace ID in X-Vela-Workspace-Id).
Windows are matched by length (18000 s, 604800 s), never by position; each
is usedCredits / limitCredits. Inference keys cannot read these endpoints.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import web_failure
from ._sdk import Context, Response, error, ok, period_label, window

SPEC = {
    "id": "opendesign",
    "name": "OpenDesign",
    "shortName": "O",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://open-design.ai/cloud/dashboard",
    "defaultDetail": "Paste an amr-api.open-design.ai Cookie header to read subscription usage",
    "auth": "web",
    "setup": "cookie in providers.json (the Cookie header of the website's quota request to amr-api.open-design.ai, with __Secure-better-auth.session_token), or browser cookies",
    "source": "GET https://amr-api.open-design.ai/api/v1/workspaces/current and /{workspaceId}/billing/coding-plan-usage",
    "values": "Five-hour and weekly subscription credit windows",
    "icon": None,
}

API = "https://amr-api.open-design.ai/api/v1/workspaces"
WORKSPACE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
WINDOWS = ((18000, "session"), (604800, "week"))
MAX_SAFE = 2**53 - 1


class Malformed(Exception):
    pass


def credits(value: Any) -> float:
    if isinstance(value, str) and re.fullmatch(r"\d+(\.\d+)?", value):
        value = float(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_SAFE:
        raise Malformed
    return value


def text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def usage_window(items: list[Any], seconds: int, id: str) -> dict[str, Any] | None:
    matches = [item for item in items if isinstance(item, dict) and item.get("durationSeconds") == seconds]
    if not matches:
        return None
    if len(matches) != 1:
        raise Malformed
    used, limit = credits(matches[0].get("usedCredits")), credits(matches[0].get("limitCredits"))
    if limit <= 0:
        raise Malformed
    reset = text(matches[0].get("resetsAt"))
    if reset and not re.match(r"^\d{4}-\d{2}-\d{2}T", reset):
        reset = None
    return window(id, period_label(seconds / 60), used_percent=used / limit * 100, reset_at=reset)


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["amr-api.open-design.ai"], required=["__Secure-better-auth.session_token"])
    if not cookie:
        return None

    def get(path: str, workspace: str | None = None) -> Response:
        headers = {"Cookie": cookie}
        if workspace:
            headers["X-Vela-Workspace-Id"] = workspace
        return ctx.get(f"{API}/{path}", headers=headers)

    current = get("current")
    if current.status != 200 or current.error:
        return web_failure(current, "OpenDesign", expired=(401,))
    workspace = current.data if isinstance(current.data, dict) else {}
    workspace_id = text(workspace.get("workspaceId"))
    if not workspace_id or not WORKSPACE_ID.match(workspace_id):
        return error("OpenDesign usage response format changed")

    response = get(f"{workspace_id}/billing/coding-plan-usage", workspace_id)
    if response.status != 200 or response.error:
        return web_failure(response, "OpenDesign", expired=(401,))
    usage = response.data
    if (not isinstance(usage, dict) or usage.get("workspaceId") != workspace_id
            or not isinstance(usage.get("eligible"), bool) or not isinstance(usage.get("windows"), list)):
        return error("OpenDesign usage response format changed")
    if not usage["eligible"]:
        return error("OpenDesign subscription usage is unavailable for this workspace")
    try:
        windows = [usage_window(usage["windows"], seconds, id) for seconds, id in WINDOWS]
    except Malformed:
        return error("OpenDesign usage response format changed")
    if not any(windows):
        return error("OpenDesign subscription usage is unavailable for this workspace")
    tier = text(usage.get("tier")) or text(workspace.get("personalMembershipTier"))
    return ok(windows, detail=tier.capitalize() if tier else None)
