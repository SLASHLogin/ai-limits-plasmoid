# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's llmproxy.ts (https://github.com/steipete/CodexBar, MIT).
"""LLM Proxy: aggregate quota from an LLM-API-Key-Proxy compatible gateway.

/v1/quota-stats reports, per upstream provider, its credential pool and
quota groups with a remaining percentage. The tightest group is the quota
window; request and spend totals go in the detail.
"""

from __future__ import annotations

import math
from typing import Any

from ._sdk import Context, dig, endpoint_url, error, failure, iso, money, num, ok, window

SPEC = {
    "id": "llmproxy",
    "name": "LLM Proxy",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://github.com/Mirrowel/LLM-API-Key-Proxy",
    "defaultDetail": "Add an LLM Proxy API key and baseUrl to read quota",
    "auth": "api",
    "setup": "apiKey and baseUrl in providers.json, or LLM_PROXY_API_KEY and LLM_PROXY_BASE_URL",
    "source": "GET {baseUrl}/v1/quota-stats",
    "values": "Lowest remaining quota group (%) with reset; requests and approx. spend",
    "icon": None,
}


def quota_groups(stats: dict[str, Any]) -> list[Any]:
    groups = stats.get("quota_groups")
    if isinstance(groups, dict):
        return list(groups.values())
    return groups if isinstance(groups, list) else []


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("LLM_PROXY_API_KEY",))
    if not token:
        return None
    raw = ctx.setting("baseUrl", ("LLM_PROXY_BASE_URL",))
    if not raw:
        return error("Set baseUrl to your LLM Proxy in providers.json")
    base = endpoint_url(raw, http="private")
    if base is None:
        return error("LLM Proxy baseUrl must be HTTPS (HTTP only on a private network)")
    root_url = base if base.endswith("/v1") else f"{base}/v1"

    response = ctx.get(f"{root_url}/quota-stats", bearer=token)
    if not response.ok:
        return failure(response, "LLM Proxy quota request")
    root = response.data
    providers = dig(root, "providers")
    if not isinstance(providers, dict):
        return error("LLM Proxy answered without provider stats")

    now = ctx.now().isoformat()
    remaining: list[float] = []
    resets: list[str] = []
    requests = cost = 0.0
    for stats in providers.values():
        if not isinstance(stats, dict):
            continue
        requests += num(stats.get("total_requests")) or 0
        cost += num(stats.get("approx_cost")) or 0
        for group in quota_groups(stats):
            value = num(dig(group, "remaining_percent"))
            if value is not None:
                remaining.append(value)
            reset = iso(dig(group, "reset_time"))
            if reset and reset > now:
                resets.append(reset)

    summary = dig(root, "summary") if isinstance(dig(root, "summary"), dict) else {}
    total_requests = num(summary.get("total_requests"))
    total_cost = num(summary.get("approx_cost"))
    if total_requests is None:
        total_requests = requests
    if total_cost is None and cost > 0:
        total_cost = cost
    parts = []
    if math.isfinite(total_requests):
        parts.append(f"{int(total_requests):,} requests")
    if total_cost is not None and math.isfinite(total_cost):
        parts.append(f"~{money(total_cost)}")

    quota = window("quota", "Quota", remaining_percent=min(remaining), reset_at=min(resets) if resets else None) if remaining else None
    return ok([quota], detail=" · ".join(parts) or None, source_url=base)
