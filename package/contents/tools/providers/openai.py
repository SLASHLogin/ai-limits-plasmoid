# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's openai.js (https://github.com/steipete/CodexBar, MIT).
"""OpenAI API Platform: month-to-date organization spend, or a legacy credit balance.

An organization Admin API key reads /v1/organization/costs, summed from the
first of the month. OpenAI reports no budget there, so the spend is a detail
line, not a window. Keys that cannot read organization costs fall back to the
legacy /v1/dashboard/billing/credit_grants balance, as CodexBar does, except
for a project-scoped Admin key: that fallback is not project-filtered.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ._sdk import (
    Context,
    Response,
    balance,
    dig,
    error,
    failure,
    forbidden,
    iso,
    money,
    month_start,
    num,
    ok,
    unauthenticated,
    window,
)

SPEC = {
    "id": "openai",
    "name": "OpenAI",
    "shortName": "O",
    "symbol": "openai-symbolic.svg",
    "url": "https://platform.openai.com/usage",
    "defaultDetail": "Add an OpenAI Admin API key to read spend",
    "auth": "api",
    "setup": "apiKey (an Admin key, sk-admin-…) in providers.json, or OPENAI_ADMIN_KEY / OPENAI_API_KEY; "
             "optional projectId (OPENAI_PROJECT_ID) and organizationId (OPENAI_ORGANIZATION_ID)",
    "source": "GET https://api.openai.com/v1/organization/costs; fallback GET /v1/dashboard/billing/credit_grants",
    "values": "Month-to-date organization spend (USD); legacy keys: API credit grants",
    "icon": {"from": "Lobe Icons openai.svg", "license": "MIT", "mark": "OpenAI logo", "owner": "OpenAI"},
}

BASE = "https://api.openai.com/v1"
MAX_PAGES = 10


def month_spend(ctx: Context, key: str, project: str | None) -> tuple[float, None] | tuple[None, Response]:
    """The month's summed cost buckets, or the response that stopped the read."""
    params: dict[str, Any] = {
        "start_time": int(month_start(ctx.now()).timestamp()),
        "bucket_width": "1d",
        "limit": 31,
    }
    if project:
        params["project_ids"] = project
    total = 0.0
    page = None
    seen: set[str] = set()
    for _ in range(MAX_PAGES):
        query = dict(params, page=page) if page else params
        response = ctx.get(f"{BASE}/organization/costs", bearer=key, params=query)
        if not response.ok:
            return None, response
        body = response.data
        buckets = dig(body, "data")
        if not isinstance(buckets, list):
            return None, Response(200, error="the costs response has no buckets")
        for bucket in buckets:
            for item in dig(bucket, "results") or []:
                amount = num(dig(item, "amount", "value"), allow_negative=True)
                if amount is not None:
                    total += amount
        page = dig(body, "next_page")
        if dig(body, "has_more") is not True or not isinstance(page, str) or not page or page in seen:
            break
        seen.add(page)
    return total, None


def credit_grants(ctx: Context, key: str) -> dict[str, Any]:
    organization = ctx.setting("organizationId", ("OPENAI_ORGANIZATION_ID", "OPENAI_ORG_ID"))
    headers = {"OpenAI-Organization": str(organization)} if organization else {}
    response = ctx.get(f"{BASE}/dashboard/billing/credit_grants", bearer=key, headers=headers)
    if response.status == 401:
        return unauthenticated("OpenAI rejected the key; use an organization Admin API key")
    if response.status == 403:
        return forbidden("Key cannot read usage or credit grants; use an organization Admin API key")
    if not response.ok:
        return failure(response, "OpenAI credit balance request")
    body = response.data if isinstance(response.data, dict) else {}
    granted = num(body.get("total_granted"))
    used = num(body.get("total_used"))
    available = num(body.get("total_available"), allow_negative=True)
    if granted is None or used is None or available is None:
        return error("OpenAI answered without credit balance totals")
    now = ctx.now()
    expiries = sorted(
        moment for moment in (iso(dig(grant, "expires_at")) for grant in dig(body, "grants", "data") or [])
        if moment and datetime.fromisoformat(moment) > now
    )
    reset = expiries[0] if expiries else None
    if granted > 0:
        return ok([window("credits", "Credits", used=used, limit=granted, reset_at=reset, currency="USD")],
                  detail=f"{money(max(0.0, available))} available")
    return ok(balances=[balance("credits", "Credits", available, "USD")])


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("OPENAI_ADMIN_KEY", "OPENAI_API_KEY"))
    if not key:
        return None
    project = ctx.setting("projectId", ("OPENAI_PROJECT_ID",))
    project = str(project) if project else None
    # Only a plain OPENAI_API_KEY may fall back when a project is set: the
    # credit grants are organization-wide, which would misreport a project.
    legacy_key = not ctx.setting("apiKey") and not ctx.env.get("OPENAI_ADMIN_KEY", "").strip()
    allow_fallback = project is None or legacy_key

    spend, stopped = month_spend(ctx, key, project)
    if spend is not None:
        scope = f" · {project}" if project else ""
        return ok(detail=f"{money(max(0.0, spend))} this month{scope}")

    if allow_fallback:
        fallback = credit_grants(ctx, key)
        if fallback["state"] in ("ok", "unknown"):
            return fallback
        if stopped.status in (401, 403):
            return fallback
    if stopped.status == 401 and not stopped.error:
        return unauthenticated("OpenAI rejected the key; use an organization Admin API key")
    if stopped.status == 403 and not stopped.error:
        return forbidden("Key cannot read organization costs; use an Admin API key, not a project key")
    return failure(stopped, "OpenAI costs request")
