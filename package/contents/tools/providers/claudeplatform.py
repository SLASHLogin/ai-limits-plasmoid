# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's claudeplatform.ts (https://github.com/steipete/CodexBar, MIT).
"""Claude Platform: the Claude Console organization's prepaid API credits.

Separate from the Claude subscription limits: this reads the Console billing
page's own endpoints on platform.claude.com with the Console session
(`sessionKey`). /api/organizations lists the organizations; the first one
with the `api` capability whose /prepaid/credits this member may read wins.
Amounts are minor units scaled by balance.credits.exponent (default 2).
The soonest-expiring subscription API credit grant and purchased grant are
shown as windows; grants expire rather than reset, so they carry no reset.
Month-to-date spend from /current_spend is optional. The Admin API is not
available to individual accounts and inference keys cannot read billing.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ._c2 import session_expired, web_failure
from ._sdk import Context, Response, balance, error, forbidden, iso, ok, window

SPEC = {
    "id": "claudeplatform",
    "name": "Claude Platform",
    "shortName": "P",
    "symbol": "claudeplatform-symbolic.svg",
    "url": "https://platform.claude.com/settings/billing",
    "defaultDetail": "Paste a platform.claude.com Cookie header to read API credits",
    "auth": "web",
    "setup": "cookie in providers.json (a platform.claude.com Cookie header with sessionKey), or browser cookies",
    "source": "GET https://platform.claude.com/api/organizations, /api/organizations/{id}/prepaid/credits and /current_spend",
    "values": "API credit balance, subscription and purchased credit grants, spend this month",
    "icon": {"from": "Lobe Icons anthropic.svg", "license": "MIT", "mark": "Anthropic logo", "owner": "Anthropic, PBC"},
}

ORIGIN = "https://platform.claude.com"
ORGANIZATION_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
MAX_SAFE = 2**53 - 1


class Invalid(Exception):
    pass


def minor(value: Any, field: str) -> int:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) > MAX_SAFE:
        raise Invalid(field)
    return value


def expiry(value: Any) -> datetime | None:
    """A grant's expiry; a malformed date is an unknown expiry, not a failure."""
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T", value.strip()):
        return None
    parsed = iso(value)
    return datetime.fromisoformat(parsed) if parsed else None


def grants(credits: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    found = []
    for field, purchased in (("promo_tranches", False), ("tranches", True)):
        items = credits.get(field)
        if items is None:
            continue
        if not isinstance(items, list):
            raise Invalid(field)
        for item in items:
            if not isinstance(item, dict):
                raise Invalid("credit grant")
            granted = minor(item.get("granted_amount_minor_units"), "granted credit")
            remaining = minor(item.get("remaining_amount_minor_units"), "remaining credit")
            expires = expiry(item.get("expires_at"))
            if granted <= 0 or (expires and expires <= now):
                continue
            found.append({
                "program": item.get("program_id"),
                "purchased": purchased,
                "granted": granted,
                "remaining": max(0, remaining),
                "expires": expires,
            })
    # Soonest expiry first; grants without an expiry last.
    found.sort(key=lambda grant: (grant["expires"] is None, grant["expires"] or now))
    return found


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["platform.claude.com"], required=["sessionKey"])
    if not cookie:
        return None

    def get(path: str) -> Response:
        return ctx.get(f"{ORIGIN}{path}", headers={"Cookie": cookie})

    # The organization list doubles as the session check: a rejected cookie answers 401 or 403.
    listing = get("/api/organizations")
    if listing.status != 200 or listing.error:
        return web_failure(listing, "Claude Console")
    organizations = listing.data
    if not isinstance(organizations, list):
        return error("Could not parse Claude Console organizations")
    candidates = []
    for organization in organizations:
        if not isinstance(organization, dict):
            return error("Could not parse Claude Console organizations")
        capabilities = organization.get("capabilities")
        if not isinstance(capabilities, list) or "api" not in capabilities:
            continue
        uuid = organization.get("uuid").strip() if isinstance(organization.get("uuid"), str) else ""
        if not ORGANIZATION_ID.match(uuid):
            return error("Could not parse the Claude Console organization ID")
        candidates.append(uuid)
    if not candidates:
        return forbidden("This account has no Claude Console API organization")

    selected = credits = None
    for uuid in candidates:
        response = get(f"/api/organizations/{uuid}/prepaid/credits")
        if response.status == 403:
            continue
        if response.status == 401:
            return session_expired("Claude Console")
        if response.status != 200 or response.error:
            return web_failure(response, "Claude Console")
        selected, credits = uuid, response.data
        break
    if selected is None:
        return forbidden("Claude Console billing access was denied; ask the organization owner for billing access")

    try:
        if not isinstance(credits, dict):
            raise Invalid("credit balance")
        currency = credits.get("currency") or "USD"
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency.strip()):
            raise Invalid("currency")
        currency = currency.strip()
        exponent = 2
        reported = credits.get("balance")
        if reported is not None:
            if not isinstance(reported, dict) or not isinstance(reported.get("credits") or {}, dict):
                raise Invalid("balance")
            value = (reported.get("credits") or {}).get("exponent")
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 4:
                    raise Invalid("currency exponent")
                exponent = value
        scale = 10 ** exponent
        total = minor(credits.get("amount"), "credit balance") / scale
        found = grants(credits, ctx.now())
    except Invalid as invalid:
        return error(f"Could not parse Claude Console {invalid}")

    # The soonest-expiring grant that still has credit is the one about to be lost.
    subscription = next((g for g in found if g["program"] == "subscription_api_credit" and g["remaining"] > 0), None)
    bought = [g for g in found if g["purchased"]]
    purchased = next((g for g in bought if g["remaining"] > 0), bought[0] if bought else None)
    windows = [
        window(id, label, remaining=grant["remaining"] / scale, limit=grant["granted"] / scale, currency=currency)
        for id, label, grant in (("api_credit", "API credit", subscription), ("purchased", "Purchased", purchased))
        if grant
    ]

    detail = None
    spend = get(f"/api/organizations/{selected}/current_spend")
    if spend.ok and isinstance(spend.data, dict):
        try:
            amount = minor(spend.data.get("amount"), "spend")
        except Invalid:
            amount = -1
        if amount >= 0:
            value = amount / scale
            detail = f"${value:,.2f} this month" if currency == "USD" else f"{value:,.2f} {currency} this month"
    return ok(windows, balances=[balance("credits", "Credits", total, currency)], detail=detail or "Spend unavailable")
