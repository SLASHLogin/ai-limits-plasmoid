# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's googledeveloper.ts (https://github.com/steipete/CodexBar, MIT).
"""Google Developer Program: the monthly Gen AI & Cloud credit of Google AI Pro and Ultra.

Google has no API for it, so this reads what me.developers.google.com/benefits
shows, with the Google session cookies. The page carries an XSRF token
(`SNlM0e`) and the signed-in address (`oPEP7c`); the token goes to the
page's batchexecute RPC `Ro0AYc`, whose benefit type 19 is the credit, read
by array position. A browser may hold several Google accounts: authuser 0..7
are walked until one has an applied credit. Only the current monthly grant
is covered, not older still-valid grants. The address is never shown.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from ._sdk import Context, Response, error, forbidden, ok, rate_limited, unauthenticated, window

SPEC = {
    "id": "googledeveloper",
    "name": "Google Developer",
    "shortName": "G",
    "symbol": "googledeveloper-symbolic.svg",
    "url": "https://me.developers.google.com/benefits",
    "defaultDetail": "Paste a me.developers.google.com Cookie header to read Cloud credits",
    "auth": "web",
    "setup": "cookie in providers.json (a Cookie header from a signed-in me.developers.google.com request), or browser cookies",
    "source": "GET https://me.developers.google.com/benefits, then POST /_/GoogleDeveloperProfile/data/batchexecute (rpc Ro0AYc)",
    "values": "Monthly Gen AI & Cloud credit left of the grant, with its expiry",
    "icon": {"from": "Lobe Icons google.svg", "license": "MIT", "mark": "Google logo", "owner": "Google LLC"},
}

ORIGIN = "https://me.developers.google.com"
MAX_ACCOUNTS = 8
CLOUD_CREDIT = 19
MAX_SAFE = 2**53 - 1


class Invalid(Exception):
    pass


def page_value(html: str, key: str) -> str | None:
    """A WIZ_global_data value; they are JSON string literals."""
    match = re.search(r'"' + re.escape(key) + r'":("(?:[^"\\]|\\.)*")', html)
    if not match:
        return None
    try:
        value = json.loads(match.group(1))
    except ValueError:
        raise Invalid from None
    return value or None


def array(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise Invalid
    return value


def item(values: list[Any], index: int) -> Any:
    return values[index] if index < len(values) else None


def integer(value: Any) -> int:
    # Google Money arrays omit zero units and nanos.
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or abs(value) > MAX_SAFE:
        raise Invalid
    return value


def money(value: Any) -> tuple[str, float]:
    values = array(value)
    currency = item(values, 0)
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise Invalid
    return currency, integer(item(values, 1)) + integer(item(values, 2)) / 1e9


def timestamp(value: Any) -> datetime | None:
    seconds = value[0] if isinstance(value, list) and value else None
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 0 < seconds <= MAX_SAFE:
        return None
    try:
        return datetime.fromtimestamp(seconds, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def rpc_result(body: str) -> list[Any]:
    """The Ro0AYc entry of a chunked batchexecute response."""
    for line in body.split("\n"):
        if not line.startswith("["):
            continue
        try:
            entries = array(json.loads(line))
        except ValueError:
            raise Invalid from None
        for entry in entries:
            if isinstance(entry, list) and item(entry, 0) == "wrb.fr" and item(entry, 1) == "Ro0AYc":
                return entry
    raise Invalid


def credit_summary(benefits: list[Any], now: datetime) -> tuple[dict[str, Any] | None, bool, bool]:
    """(applied credit, any unapplied grant, any applied grant)."""
    currency, total, left, expires = None, 0.0, 0.0, None
    unapplied = applied = False
    for raw in benefits:
        benefit = array(raw)
        if item(benefit, 0) != CLOUD_CREDIT:
            continue
        offer = array(item(benefit, 9) or [])
        billing = array(item(offer, 6) or [])
        # Unclaimed grants either omit billing details or have no remaining amount yet.
        if item(billing, 1) is None:
            unapplied = True
            continue
        applied = True
        expiry = timestamp(item(offer, 1))
        if expiry and expiry <= now:
            continue
        granted_currency, granted = money(item(billing, 0))
        remaining_currency, remaining = money(item(billing, 1))
        if granted <= 0 or remaining_currency != granted_currency or (currency and currency != granted_currency):
            raise Invalid
        currency = granted_currency
        total += granted
        remaining = max(0.0, remaining)
        left += remaining
        if remaining > 0 and expiry and (expires is None or expiry < expires):
            expires = expiry
    if currency is None:
        return None, unapplied, applied
    return {"currency": currency, "total": total, "left": left, "expires": expires}, unapplied, applied


def denied(response: Response) -> dict[str, Any] | bool:
    """True when the session is signed out; a record for other failures."""
    if response.error:
        return error(f"Google Developer Program request failed: {response.error}")
    if 300 <= response.status < 400 or response.status in (401, 403):
        return True
    if response.status == 429:
        return rate_limited()
    if response.status != 200:
        return error(f"Google Developer Program request failed (HTTP {response.status})")
    return False


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["me.developers.google.com", "google.com"], required=["SID", "__Secure-1PSID", "__Secure-3PSID"])
    if not cookie:
        return None
    emails: list[str] = []
    unapplied = applied = False
    try:
        for account in range(MAX_ACCOUNTS):
            headers = {"Cookie": cookie, "Accept": "text/html"}
            page = ctx.get(f"{ORIGIN}/benefits?authuser={account}", headers=headers)
            if page.error:  # one retry for a transient failure
                page = ctx.get(f"{ORIGIN}/benefits?authuser={account}", headers=headers)
            state = denied(page)
            if state is True:
                break
            if state:
                return state
            # A signed-out page (redirects are followed) also lacks the tokens.
            token, email = page_value(page.text, "SNlM0e"), page_value(page.text, "oPEP7c")
            if not token or not email or email in emails:
                break

            response = ctx.post(
                f"{ORIGIN}/_/GoogleDeveloperProfile/data/batchexecute",
                params={"rpcids": "Ro0AYc", "source-path": "/benefits", "hl": "en", "authuser": account, "rt": "c"},
                form={"f.req": json.dumps([[["Ro0AYc", "[]", None, "generic"]]], separators=(",", ":")), "at": token},
                headers={"Cookie": cookie, "Origin": ORIGIN, "Referer": f"{ORIGIN}/benefits"},
            )
            state = denied(response)
            if state is True:
                break
            if state:
                return state
            emails.append(email)
            result = rpc_result(response.text)
            # A per-account RPC error has no string payload: try the next account.
            if not isinstance(item(result, 2), str):
                continue
            try:
                payload = json.loads(result[2])
            except ValueError:
                raise Invalid from None
            credit, has_unapplied, has_applied = credit_summary(array(item(array(payload), 0) or []), ctx.now())
            unapplied, applied = unapplied or has_unapplied, applied or has_applied
            if credit:
                detail = f"Expires {credit['expires']:%Y-%m-%d}" if credit["expires"] else None
                return ok([window("credit", "Cloud credit", remaining=credit["left"], limit=credit["total"],
                                  currency=credit["currency"])], detail=detail)
    except Invalid:
        return error("Google Developer Program returned an unrecognized response")

    if unapplied and not applied:
        return ok(detail="Credit not applied yet; apply it at me.developers.google.com/benefits")
    if emails:
        return forbidden("No Cloud credit found; check your Google Developer Program benefits")
    return unauthenticated("Google session expired or invalid; sign in at me.developers.google.com/benefits")
