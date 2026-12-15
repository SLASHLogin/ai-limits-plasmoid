# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's abacus.ts (https://github.com/steipete/CodexBar, MIT).
"""Abacus AI: ChatLLM / RouteLLM monthly compute credits, from the web session.

_getOrganizationComputePoints gives the plan total and what is left;
_getBillingInfo adds the plan tier and next billing date, and is optional.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import cookie_header
from ._sdk import Context, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "abacus",
    "name": "Abacus AI",
    "shortName": "A",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://apps.abacus.ai/chatllm/admin/compute-points-usage",
    "defaultDetail": "Sign in to apps.abacus.ai to read credits",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header from apps.abacus.ai), or browser cookies",
    "source": "GET https://apps.abacus.ai/api/_getOrganizationComputePoints and POST /api/_getBillingInfo",
    "values": "Monthly compute credits",
    "icon": None,
}

BASE = "https://apps.abacus.ai/api"
AUTH_WORDS = re.compile(r"expired|session|login|authenticate|unauthorized|unauthenticated|forbidden")


class Rejected(Exception):
    pass


class Invalid(Exception):
    pass


def result(response: Any) -> dict[str, Any]:
    if response.status in (401, 403):
        raise Rejected()
    root = response.data
    if not isinstance(root, dict):
        raise Invalid("invalid response")
    if root.get("success") is not True or not isinstance(root.get("result"), dict):
        message = root.get("error").lower() if isinstance(root.get("error"), str) else "unknown error"
        if AUTH_WORDS.search(message):
            raise Rejected()
        raise Invalid(message)
    return root["result"]


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = cookie_header(ctx, ["apps.abacus.ai", "abacus.ai"])
    if not cookie:
        return None
    headers = {"Cookie": cookie, "Accept": "application/json", "Content-Type": "application/json"}
    response = ctx.get(f"{BASE}/_getOrganizationComputePoints", headers=headers)
    if response.status not in (401, 403) and not response.ok:
        return failure(response, "Abacus AI credits request")
    try:
        points = result(response)
    except Rejected:
        return unauthenticated("Abacus AI session expired; sign in again or paste a fresh cookie")
    except Invalid as problem:
        return error(f"Could not parse Abacus AI usage: {problem}")
    total = num(points.get("totalComputePoints"), allow_negative=True)
    left = num(points.get("computePointsLeft"), allow_negative=True)
    if total is None or left is None:
        return error("Abacus AI answered without credit fields")

    tier = reset = None
    billing = ctx.post(f"{BASE}/_getBillingInfo", json_body={}, headers=headers, timeout=5)
    if billing.ok:
        try:
            info = result(billing)
        except (Rejected, Invalid):
            info = {}
        if isinstance(info.get("currentTier"), str):
            tier = info["currentTier"].strip() or None
        next_date = info.get("nextBillingDate")
        if isinstance(next_date, str) and re.match(r"^\d{4}-\d{2}-\d{2}T", next_date):
            reset = next_date
    credits = window("credits", "Credits", used=max(0, total - left), limit=total, reset_at=reset)
    return ok([credits], detail=tier)
