# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's munito.ts (https://github.com/steipete/CodexBar, MIT).
"""Munito: today's and this month's spend against the organization's limits.

The Admin API needs a key with the "Read account data" permission; an
inference-only key gets 403. Amounts may be numeric strings. A period without
a positive limit has no meter, and its spend goes in the detail instead. The
API gives no reset time, so none is shown. The organization read is only a
fallback for the usage tier and never discards the limits.
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import Context, dig, error, failure, forbidden, money, num, ok, window

SPEC = {
    "id": "munito",
    "name": "Munito",
    "shortName": "M",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.munito.ai",
    "defaultDetail": "Add a Munito admin API key to read spend limits",
    "auth": "api",
    "setup": "apiKey (Admin API key with Read account data) in providers.json, or MUNITO_API_KEY / MUNITO_ADMIN_KEY",
    "source": "GET https://api.munito.ai/admin/v1/limits (and /organization for the tier)",
    "values": "Spend today and this month against the organization's spend limits (USD)",
    "icon": None,
}

BASE = "https://api.munito.ai/admin/v1"
UNRECOGNIZED = "Munito returned an unrecognized spend limits response"
LABELS = {"day": "Day", "month": "Month"}


class _Unrecognized(Exception):
    pass


def _money(value: Any, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, str) and not re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", value):
        raise _Unrecognized
    amount = num(value, allow_negative=True)
    if amount is None or amount < 0:
        raise _Unrecognized
    return amount


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("MUNITO_API_KEY", "MUNITO_ADMIN_KEY"))
    if not token:
        return None
    response = ctx.get(f"{BASE}/limits", bearer=token)
    if response.status == 403:
        return forbidden("Munito key needs the Read account data (Admin API) permission")
    if not response.ok:
        return failure(response, "Munito limits request")
    body = response.data
    if not isinstance(body, dict) or not isinstance(body.get("periods"), list):
        return error(UNRECOGNIZED)

    periods: dict[str, dict[str, Any]] = {}
    try:
        for entry in body["periods"]:
            if not isinstance(entry, dict):
                raise _Unrecognized
            kind = _text(entry.get("period"))
            if kind not in LABELS or kind in periods:
                continue
            periods[kind] = {
                "spent": _money(entry.get("spent_usd")),
                "limit": _money(entry.get("limit_usd"), optional=True),
                "stopped": _text(entry.get("stopped_until")),
            }
    except _Unrecognized:
        return error(UNRECOGNIZED)

    windows = []
    for kind in ("day", "month"):
        entry = periods.get(kind)
        if entry and entry["limit"]:
            windows.append(window(kind, LABELS[kind], used=entry["spent"], limit=entry["limit"], currency="USD"))

    tier = _text(body.get("usage_tier"))
    if tier is None:
        organization = ctx.get(f"{BASE}/organization", bearer=token)
        if organization.ok:
            tier = _text(dig(organization.data, "usage_tier"))

    if any(entry["stopped"] for entry in periods.values()):
        detail = "Spending stopped by a limit"
    elif not windows and periods:
        kind = "month" if "month" in periods else "day"
        detail = f"{money(periods[kind]['spent'])} {'this month' if kind == 'month' else 'today'}"
    else:
        detail = f"Tier {tier}" if tier else None
    return ok(windows, detail=detail)
