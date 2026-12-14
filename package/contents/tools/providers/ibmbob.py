# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's IBMBobUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""IBM Bob: monthly Bobcoins used against the team budgets.

The profile lists the key's subscription instances and their teams; each
team's budget is read from the instance's regional API host, which must be
under bob.ibm.com before the key is sent there. Usage is summed over every
visible team, and the meter appears only when every team has a budget. A JWT
(a Bob session) is sent as Bearer, anything else as Bob Shell's "Apikey".
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any
from urllib.parse import quote, urlsplit

from ._sdk import Context, error, failure, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "ibmbob",
    "name": "IBM Bob",
    "shortName": "B",
    "symbol": "ibmbob-symbolic.svg",
    "url": "https://bob.ibm.com",
    "defaultDetail": "Add an IBM Bob API key to read Bobcoin usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or BOBSHELL_API_KEY",
    "source": "GET https://api.us-east.bob.ibm.com/admin/v1/profile and the regional /admin/v1/teams/{team}/users/{user}",
    "values": "Monthly Bobcoins used against the team budgets",
    "icon": {"from": "Lobe Icons ibm.svg", "license": "MIT", "mark": "IBM logo", "owner": "International Business Machines Corporation"},
}

BASE = "https://api.us-east.bob.ibm.com"
UNRECOGNIZED = "IBM Bob returned an unrecognized usage response"


class _Untrusted(Exception):
    pass


def _is_jwt(token: str) -> bool:
    parts = token.split(".")
    if len(parts) != 3:
        return False
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return isinstance(json.loads(base64.urlsafe_b64decode(payload)), dict)
    except (binascii.Error, ValueError):
        return False


def _regional_base(domain: Any) -> str:
    if not isinstance(domain, str) or not domain.strip():
        return BASE
    domain = domain.strip()
    host = domain if domain.lower().startswith("api.") else f"api.{domain}"
    try:
        parts = urlsplit(f"https://{host}")
        port = parts.port
    except ValueError:
        raise _Untrusted
    name = (parts.hostname or "").lower()
    if (parts.username or parts.password or port is not None or parts.path or parts.query or parts.fragment
            or not (name == "bob.ibm.com" or name.endswith(".bob.ibm.com"))):
        raise _Untrusted
    return f"https://{name}"


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("BOBSHELL_API_KEY",))
    if not token:
        return None
    auth = {"Authorization": f"Bearer {token}" if _is_jwt(token) else f"Apikey {token}"}

    def rejected(response: Any) -> dict[str, Any]:
        if response.status in (401, 403):
            return unauthenticated("IBM Bob rejected the API key; check that it can read subscription usage")
        return failure(response, "IBM Bob usage request")

    profile = ctx.get(f"{BASE}/admin/v1/profile", headers=auth)
    if not profile.ok:
        return rejected(profile)
    instances = profile.data.get("instances") if isinstance(profile.data, dict) else None
    if not isinstance(instances, list):
        return error(UNRECOGNIZED)

    used_total, limits, resets, plans, teams = 0.0, [], [], set(), 0
    for instance in instances:
        if not isinstance(instance, dict) or not isinstance(instance.get("teams"), list):
            return error(UNRECOGNIZED)
        user = _text(instance.get("user_id"))
        instance_id = _text(instance.get("instance_id"))
        if not user or not instance_id:
            continue
        try:
            base = _regional_base(instance.get("region_domain"))
        except _Untrusted:
            return error("IBM Bob returned an untrusted regional API host")
        if _text(instance.get("plan_name")):
            plans.add(_text(instance.get("plan_name")))
        reset = iso(instance.get("refresh_at")) if num(instance.get("refresh_at")) != 0 else None
        for team in instance["teams"]:
            team_id = _text(team.get("id")) if isinstance(team, dict) else None
            if not team_id:
                continue
            response = ctx.get(
                f"{base}/admin/v1/teams/{quote(team_id, safe='')}/users/{quote(user, safe='')}",
                headers={**auth, "x-instance-id": instance_id, "x-team-id": team_id},
            )
            if not response.ok:
                return rejected(response)
            budget = response.data if isinstance(response.data, dict) else {}
            usage = num(budget.get("usage"), allow_negative=True)
            if usage is None:
                return error(UNRECOGNIZED)
            raw_limit = budget.get("budget_limit")
            limit = num(raw_limit if raw_limit is not None else team.get("budget_limit"))
            used_total += max(0.0, usage)
            limits.append(limit)
            if reset:
                resets.append(reset)
            teams += 1
    if not teams:
        return error("IBM Bob returned no subscription instances or teams for this key")

    used = int(used_total) if used_total == int(used_total) else round(used_total, 2)
    meter = None
    if all(limit is not None for limit in limits):
        meter = window("bobcoins", "Month", used=used, limit=sum(limits), reset_at=min(resets) if resets else None)
    detail = ", ".join(sorted(plans)) or None
    if meter is None:
        detail = f"{used:,} Bobcoins used" + (f" · {detail}" if detail else "")
    return ok([meter], detail=detail)
