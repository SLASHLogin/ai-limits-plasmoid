# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's v0.ts (https://github.com/steipete/CodexBar, MIT).
"""v0: the billing-cycle balance and the API rate limit of a v0 Platform API key.

/v1/user/billing reports either token billing (a cycle balance plus an
on-demand balance) or a legacy allowance; /v1/rate-limits the request quota.
Amounts keep v0's own units: nothing is labelled as dollars.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, Response, balance, dig, error, failure, forbidden, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "v0",
    "name": "v0",
    "shortName": "V",
    "symbol": "v0-symbolic.svg",
    "url": "https://v0.app/settings/billing",
    "defaultDetail": "Add a v0 Platform API key to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or V0_API_KEY; optional scope (a project ID or slug, V0_SCOPE)",
    "source": "GET https://api.v0.dev/v1/user/billing and /v1/rate-limits",
    "values": "Billing-cycle balance or allowance, API rate limit, on-demand balance",
    "icon": {"from": "Lobe Icons v0.svg", "license": "MIT", "mark": "v0 logo", "owner": "Vercel Inc."},
}

BASE = "https://api.v0.dev/v1"


class Stop(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__()
        self.record = record


def get_json(ctx: Context, path: str, key: str, scope: str | None) -> dict[str, Any]:
    response: Response = ctx.get(f"{BASE}{path}", bearer=key, params={"scope": scope} if scope else None)
    if response.status == 401 and not response.error:
        raise Stop(unauthenticated("v0 rejected the API key"))
    if response.status == 403 and not response.error:
        raise Stop(forbidden("v0 denied access to this scope"))
    if not response.ok:
        raise Stop(failure(response, "v0 usage request"))
    if not isinstance(response.data, dict):
        raise Stop(error(f"Could not parse v0 usage: {path}"))
    return response.data


def reset(value: Any) -> str | None:
    stamp = num(value)
    if stamp is None or stamp <= 0:
        return None
    return iso(stamp)


def number(value: Any, field: str, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or num(value, allow_negative=True) is None:
        raise Stop(error(f"Could not parse v0 usage: {field}"))
    return value


def quota_window(id: str, label: str, payload: Any, field: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        raise Stop(error(f"Could not parse v0 usage: {field}"))
    limit = number(payload.get("limit"), f"{field}.limit")
    remaining = number(payload.get("remaining"), f"{field}.remaining", optional=True)
    if limit < 0:
        raise Stop(error(f"Could not parse v0 usage: {field}.limit"))
    if remaining is None:
        return None  # a known limit without a remaining amount: no invented percentage
    return window(id, label, remaining=min(limit, max(0, remaining)), limit=limit, reset_at=reset(payload.get("reset")))


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("V0_API_KEY",))
    if not key:
        return None
    scope = str(ctx.setting("scope", ("V0_SCOPE",), "")).strip() or None
    try:
        billing = get_json(ctx, "/user/billing", key, scope)
        kind = billing.get("billingType")
        data = billing.get("data")
        on_demand = None
        if kind == "token":
            total = number(dig(data, "balance", "total"), "billing.data.balance.total")
            remaining = number(dig(data, "balance", "remaining"), "billing.data.balance.remaining")
            cycle = dig(data, "billingCycle")
            if not isinstance(cycle, dict) or total < 0:
                raise Stop(error("Could not parse v0 usage: billing.data.billingCycle"))
            billing_window = window("billing", "Billing", remaining=min(total, max(0, remaining)), limit=total,
                                    reset_at=reset(cycle.get("end")))
            raw_on_demand = dig(data, "onDemand")
            if raw_on_demand is not None:
                amount = number(dig(raw_on_demand, "balance"), "billing.data.onDemand.balance")
                on_demand = balance("ondemand", "On-demand", amount)
        elif kind == "legacy":
            billing_window = quota_window("billing", "Billing", data, "billing.data")
        else:
            raise Stop(error("Could not parse v0 usage: billingType"))
        rate = quota_window("rate", "Rate limit", get_json(ctx, "/rate-limits", key, scope), "rate limit response")
    except Stop as stop:
        return stop.record
    return ok([billing_window, rate], balances=[on_demand], detail=f"{kind.capitalize()} billing")
