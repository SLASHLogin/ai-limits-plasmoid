# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's aerostack.ts (https://github.com/steipete/CodexBar, MIT).
"""Aerostack: the account's monthly AI tokens against its allowance.

Reads the billing API with the account JWT (not an Agent Endpoint key). The
response names the period ("2026-03") but no reset instant, so none is
derived; usage above the allowance is kept as reported.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._sdk import Context, dig, error, failure, ok, window

SPEC = {
    "id": "aerostack",
    "name": "Aerostack",
    "shortName": "A",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.aerostack.dev",
    "defaultDetail": "Add an Aerostack account JWT to read usage",
    "auth": "api",
    "setup": "apiKey (account JWT) in providers.json, or AEROSTACK_TOKEN",
    "source": "GET https://api.aerostack.dev/api/billing/usage",
    "values": "Monthly AI tokens against the account allowance",
    "icon": None,
}

USAGE_URL = "https://api.aerostack.dev/api/billing/usage"
UNRECOGNIZED = "Aerostack returned an unrecognized usage response"


def _counter(value: Any) -> int | None | bool:
    """A non-negative integer, None when absent, False when malformed."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or value != int(value):
        return False
    return int(value)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("AEROSTACK_TOKEN",))
    if not token:
        return None
    response = ctx.get(USAGE_URL, bearer=token)
    if not response.ok:
        return failure(response, "Aerostack usage request")

    data = response.data if isinstance(response.data, dict) else {}
    tokens = dig(data, "usage", "ai_tokens")
    if not isinstance(tokens, dict):
        return error(UNRECOGNIZED)
    used, limit = _counter(tokens.get("used")), _counter(tokens.get("limit"))
    if used is False or limit is False or (used is None and limit is None):
        return error(UNRECOGNIZED)
    period = data.get("period")
    if period is not None and not (isinstance(period, str) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period)):
        return error(UNRECOGNIZED)

    tier = data.get("tier")
    detail = tier.strip().capitalize() if isinstance(tier, str) and tier.strip() else None
    month = window("tokens", "Month", used=used, limit=limit) if used is not None and limit else None
    if month is None and used is not None:
        detail = f"{used:,} tokens this month" + (f" · {detail}" if detail else "")
    return ok([month], detail=detail)
