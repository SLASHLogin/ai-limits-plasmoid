# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's chatbox.ts (https://github.com/steipete/CodexBar, MIT).
"""Chatbox AI: the quota pools of a Chatbox license key.

The public Chatbox client reads /api/license/detail/realtime with the bare
license key in Authorization (no Bearer prefix). The pools are compute
points and image counts, not money: the plan pool, rewards ("Credits"),
top-up packs, and image generations. Combined counters already include
rewards, so pools are never added together.
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import Context, dig, error, failure, iso, ok, unauthenticated, window

SPEC = {
    "id": "chatbox",
    "name": "Chatbox AI",
    "shortName": "C",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://chatboxai.app",
    "defaultDetail": "Add a Chatbox AI license key to read quotas",
    "auth": "api",
    "setup": "apiKey (License Key) in providers.json, or CHATBOX_LICENSE_KEY",
    "source": "GET https://api.chatboxai.app/api/license/detail/realtime",
    "values": "Plan quota with reset, reward credits, top-up credits, image generations (counts)",
    "icon": None,
}

BAD_KEY = re.compile(r"[\s\x00-\x1f\x7f-\x9f]")
INVALID = "Chatbox AI license key is invalid; update it in providers.json"


def counter(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**53 else None


def pool(item: Any, used_key: str, limit_key: str) -> tuple[int, int] | None:
    if not isinstance(item, dict):
        return None
    used, limit = counter(item.get(used_key)), counter(item.get(limit_key))
    return (used, limit) if used is not None and limit is not None else None


def date(value: Any) -> str | None:
    return iso(value) if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}T", value) else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("CHATBOX_LICENSE_KEY",))
    if not key:
        return None
    if len(key) > 4096 or BAD_KEY.search(key):
        return unauthenticated(INVALID)
    response = ctx.get("https://api.chatboxai.app/api/license/detail/realtime",
                       headers={"Authorization": key, "Cache-Control": "no-store"})
    if response.status == 401:
        return unauthenticated(INVALID)
    if not response.ok:
        return failure(response, "Chatbox AI license request")
    data = dig(response.data, "data")
    if not isinstance(data, dict) or dig(response.data, "error"):
        return error("Chatbox AI answered with an unrecognized license format")

    now = ctx.now().isoformat()
    plan = rewards_from_details = None
    details = data.get("unified_token_usage_details")
    for item in details if isinstance(details, list) else []:
        if not isinstance(item, dict):
            continue
        value = pool(item, "token_usage", "token_limit")
        if item.get("type") == "plan":
            plan = value
        elif value:
            expires = date(item.get("expires_at"))
            if expires and expires <= now:
                continue
            base = rewards_from_details or (0, 0)
            rewards_from_details = (base[0] + value[0], base[1] + value[1])
    total = pool(data, "unified_token_usage", "unified_token_limit")
    reward_record = data.get("aggregated_reward_details")
    rewards = pool(reward_record, "token_usage", "token_limit") if isinstance(reward_record, dict) else rewards_from_details
    expansion = pool(data, "expansion_pack_usage", "expansion_pack_limit")
    images = pool(data, "image_used_count", "image_total_quota")
    if not any((plan, total, rewards, expansion, images)):
        return error("Chatbox AI answered without quota counters")

    status = data.get("status") if isinstance(data.get("status"), str) else None
    expires = date(data.get("token_expire_time")) or date(data.get("expires_at"))
    usable = status in (None, "active") and (not expires or expires > now)
    windows = []
    if plan and usable:
        upcoming = date(data.get("token_next_refresh_time"))
        reset = upcoming if upcoming and upcoming > now and (not expires or upcoming < expires) else None
        windows.append(window("plan", "Plan", used=plan[0], limit=plan[1], reset_at=reset))
    if not plan and total:
        windows.append(window("quota", "Quota", used=total[0], limit=total[1]))
    for id, label, value in (("credits", "Credits", rewards), ("topup", "Top-up", expansion), ("images", "Images", images)):
        if value:
            windows.append(window(id, label, used=value[0], limit=value[1]))

    parts = []
    name = data.get("name")
    if isinstance(name, str) and name.strip():
        parts.append(name.strip()[:60])
    if status and status != "active":
        parts.append(status.capitalize())
    elif expires and expires <= now:
        parts.append("Expired")
    return ok(windows, detail=" · ".join(parts) or None)
