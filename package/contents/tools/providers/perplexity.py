# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's perplexity.js (https://github.com/steipete/CodexBar, MIT).
"""Perplexity: the account's credit pools, read with the web session cookie.

/rest/billing/credits lists credit grants (recurring, promotional, purchased)
and the total spent; spend is drawn from recurring credits first, then
purchased, then bonus, as Perplexity bills it. API-platform accounts without
consumer billing answer 404 no_ubb_customer; their API Console organization
balances are read instead, with the console's own session cookie.
"""

from __future__ import annotations

import re
from typing import Any

from ._web import credentials, is_bare
from ._sdk import BROWSER_UA, Context, balance, dig, error, failure, find_cookie, num, ok, unauthenticated, window

SPEC = {
    "id": "perplexity",
    "name": "Perplexity",
    "shortName": "P",
    "symbol": "perplexity-symbolic.svg",
    "url": "https://www.perplexity.ai/account/usage",
    "defaultDetail": "Sign in to perplexity.ai to read credits",
    "auth": "web",
    "setup": "cookie (Cookie header or the session-token value) or sessionToken in providers.json, "
             "PERPLEXITY_COOKIE or PERPLEXITY_SESSION_TOKEN, or browser cookies; "
             "consoleCookie for API Console balances",
    "source": "GET https://www.perplexity.ai/rest/billing/credits; "
              "console.perplexity.ai/rest/pplx-api/v2/groups for API-only accounts",
    "values": "Recurring, bonus, purchased and organization credits; API Console balances (USD)",
    "icon": {"from": "Lobe Icons perplexity.svg", "license": "MIT", "mark": "Perplexity logo", "owner": "Perplexity AI, Inc."},
}

WEB = "https://www.perplexity.ai"
CONSOLE = "https://console.perplexity.ai"
QUERY = {"version": "2.18", "source": "default"}
SESSION_COOKIES = (
    "__Secure-authjs.session-token",
    "authjs.session-token",
    "__Secure-next-auth.session-token",
    "next-auth.session-token",
)
MAX_ORGANIZATIONS = 24


def session_cookies(raw: str) -> list[str]:
    """The Cookie headers to try for one credential: the session cookie alone,
    or, for a bare token, the token under each supported cookie name."""
    if is_bare(raw):
        return [f"{name}={raw.strip()}" for name in SESSION_COOKIES]
    found = find_cookie(raw, SESSION_COOKIES)
    return [f"{found[0]}={found[1]}"] if found else []


def field(data: dict[str, Any], snake: str, camel: str) -> Any:
    value = data.get(snake)
    return data.get(camel) if value is None else value


def grant_sum(grants: list[dict[str, Any]]) -> float:
    return max(0.0, sum(num(field(grant, "amount_cents", "amountCents"), allow_negative=True) or 0 for grant in grants))


def credit_windows(data: dict[str, Any], now_seconds: float) -> tuple[list[Any], str | None] | None:
    """Windows from a credits payload, or None when its fields are malformed."""
    grants = field(data, "credit_grants", "creditGrants")
    spent = num(field(data, "total_usage_cents", "totalUsageCents"), allow_negative=True)
    if not isinstance(grants, list) or spent is None:
        return None
    grants = [grant for grant in grants if isinstance(grant, dict) and isinstance(grant.get("type"), str)]
    recurring = grant_sum([grant for grant in grants if grant["type"] == "recurring"])
    promo_grants = []
    for grant in grants:
        if grant["type"] != "promotional":
            continue
        expiry = num(field(grant, "expires_at_ts", "expiresAtTs"))
        if expiry is None or expiry > now_seconds:
            promo_grants.append(grant)
    promo = grant_sum(promo_grants)
    purchased_field = num(field(data, "current_period_purchased_cents", "currentPeriodPurchasedCents")) or 0
    purchased = max(grant_sum([grant for grant in grants if grant["type"] == "purchased"]), purchased_field, 0)

    remaining = spent
    recurring_used = min(remaining, recurring)
    remaining -= recurring_used
    purchased_used = min(remaining, purchased)
    remaining -= purchased_used
    promo_used = min(remaining, promo)

    renewal = num(field(data, "renewal_date_ts", "renewalDateTs"))
    windows = [
        window("credits", "Credits", used=max(0, recurring_used), limit=recurring, reset_at=renewal),
        window("bonus", "Bonus", used=max(0, promo_used), limit=promo),
        window("purchased", "Purchased", used=max(0, purchased_used), limit=purchased),
    ]
    org_draws = num(field(data, "org_pool_draws_cents", "orgPoolDrawsCents"))
    org_cap = num(field(data, "org_user_cap_cents", "orgUserCapCents"))
    if org_draws is not None or org_cap is not None:
        # The org pool covers whatever balance the member's own credits do not.
        org_used = org_draws or 0
        personal_left = (recurring - recurring_used) + (purchased - purchased_used) + (promo - promo_used)
        depleted = field(data, "is_org_pool_depleted", "isOrgPoolDepleted") is True
        account_balance = num(field(data, "balance_cents", "balanceCents"), allow_negative=True) or 0
        available = 0 if depleted else max(0, account_balance - personal_left)
        windows.append(window("organization", "Organization", used=org_used, limit=org_used + available))
    plan = None
    if recurring > 0:
        plan = "Pro" if recurring < 5000 else "Max"
    return windows, plan


def console_balances(ctx: Context) -> dict[str, Any]:
    """API Console organization balances, for accounts without consumer credits."""
    raw = ctx.secret("consoleCookie", env=("PERPLEXITY_CONSOLE_COOKIE",))
    headers_list: list[str] = []
    if raw:
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
            return unauthenticated("Perplexity API Console cookie contains invalid characters")
        headers_list = session_cookies(raw)
    elif not ctx.config.get("cookie") and ctx.browser_cookies_enabled():
        # A pasted header belongs to www.perplexity.ai; only an imported
        # console-origin cookie is sent to the console.
        header = ctx.cookie(["console.perplexity.ai", "perplexity.ai"], SESSION_COOKIES)
        headers_list = session_cookies(header) if header else []
    if not headers_list:
        return unauthenticated("No consumer credits on this account; add consoleCookie to read API Console balances")
    rejected = False
    for cookie in headers_list:
        headers = {"Cookie": cookie, "Origin": CONSOLE, "Referer": f"{CONSOLE}/", "User-Agent": BROWSER_UA}
        response = ctx.get(f"{CONSOLE}/rest/pplx-api/v2/groups", params=QUERY, headers=headers)
        if response.status in (401, 403):
            rejected = True
            continue
        if not response.ok:
            return failure(response, "Perplexity API Console request")
        orgs = response.data.get("orgs") if isinstance(response.data, dict) else None
        if not isinstance(orgs, list):
            return error("Perplexity API Console answered without organizations")
        unique: dict[str, dict[str, Any]] = {}
        for org in orgs:
            org_id = org.get("api_org_id") if isinstance(org, dict) else None
            if not isinstance(org_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", org_id):
                return error("Perplexity API Console returned an invalid organization")
            if org_id not in unique or org.get("is_default_org") is True:
                unique[org_id] = org
        if not unique:
            return error("Perplexity API Console returned no API organizations")
        if len(unique) > MAX_ORGANIZATIONS:
            return error("Too many Perplexity API organizations to read together")
        ordered = sorted(unique.values(), key=lambda org: org.get("is_default_org") is not True)
        balances = []
        for index, org in enumerate(ordered):
            detail = ctx.get(f"{CONSOLE}/rest/pplx-api/v2/groups/{org['api_org_id']}", params=QUERY, headers=headers)
            if not detail.ok:
                return failure(detail, "Perplexity API Console request")
            amount = num(dig(detail.data, "customerInfo", "balance"), allow_negative=True)
            if amount is None:
                return error("Perplexity API Console returned an invalid balance")
            name = org.get("display_name") if isinstance(org.get("display_name"), str) else None
            label = (name or "").strip() or ("API" if len(ordered) == 1 else f"Organization {index + 1}")
            balances.append(balance(f"api-{index}", label, amount, "USD"))
        return ok(balances=balances, detail="API Console")
    if rejected:
        return unauthenticated("Perplexity API Console session expired; sign in at console.perplexity.ai")
    return unauthenticated("No Perplexity API Console session")


def fetch(ctx: Context) -> dict[str, Any] | None:
    candidates = credentials(
        ctx,
        ["www.perplexity.ai", "perplexity.ai"],
        SESSION_COOKIES,
        env=("PERPLEXITY_COOKIE",),
        token_env=("PERPLEXITY_SESSION_TOKEN",),
    )
    if not candidates:
        return None
    rejected = False
    data = None
    for raw in candidates:
        for cookie in session_cookies(raw):
            response = ctx.get(
                f"{WEB}/rest/billing/credits",
                params=QUERY,
                headers={"Cookie": cookie, "Origin": WEB, "Referer": f"{WEB}/account/usage", "User-Agent": BROWSER_UA},
            )
            if response.status in (401, 403):
                rejected = True
                continue
            if response.status == 404 and dig(response.data, "detail", "error_code") == "no_ubb_customer":
                return console_balances(ctx)
            if not response.ok:
                return failure(response, "Perplexity credits request")
            data = response.data
            break
        if data is not None:
            break
    if data is None:
        if rejected:
            return unauthenticated("Perplexity session expired; sign in again or paste a fresh cookie")
        return unauthenticated("No Perplexity session cookie in the pasted value")
    if not isinstance(data, dict):
        return error("Perplexity answered without credit data")
    parsed = credit_windows(data, ctx.now().timestamp())
    if parsed is None:
        return error("Perplexity credit fields were not recognized")
    windows, plan = parsed
    return ok(windows, detail=plan)
