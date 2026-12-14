# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's fireworks.js (https://github.com/steipete/CodexBar, MIT).
"""Fireworks: the account's rated spend over the last 30 days.

Fireworks has no public balance or quota endpoint, so this reads the billing
summary's line items and shows their sum as spend. The account is the
configured one, or the only account the key can see.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from ._b4a import usd
from ._sdk import Context, Response, dig, error, failure, num, ok, unauthenticated

SPEC = {
    "id": "fireworks",
    "name": "Fireworks",
    "shortName": "F",
    "symbol": "fireworks-symbolic.svg",
    "url": "https://app.fireworks.ai",
    "defaultDetail": "Add a Fireworks API key to read spend",
    "auth": "api",
    "setup": "apiKey in providers.json, or FIREWORKS_API_KEY; optional accountId (FIREWORKS_ACCOUNT_SLUG) "
             "when the key sees several accounts",
    "source": "GET https://api.fireworks.ai/v1/accounts and /v1/accounts/<id>/billing/summary",
    "values": "Rated spend over the last 30 days",
    "icon": {"from": "Lobe Icons fireworks.svg", "license": "MIT", "mark": "Fireworks AI logo", "owner": "Fireworks AI, Inc."},
}

BASE = "https://api.fireworks.ai/v1/accounts"
SLUG = re.compile(r"^[A-Za-z0-9._-]{1,256}$")
MAX_PAGES = 20


class Stop(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__()
        self.record = record


def valid_slug(slug: str) -> bool:
    return bool(SLUG.match(slug)) and slug not in (".", "..")


def checked(response: Response) -> Response:
    if response.status in (401, 403) and not response.error:
        raise Stop(unauthenticated("Fireworks rejected the API key; create a new one at app.fireworks.ai"))
    if not response.ok and response.status != 404:
        raise Stop(failure(response, "Fireworks billing request"))
    return response


def accounts(ctx: Context, key: str) -> list[str]:
    slugs: set[str] = set()
    token = ""
    seen: set[str] = set()
    for _ in range(MAX_PAGES):
        response = checked(ctx.get(BASE, bearer=key, params={"pageToken": token} if token else None, timeout=15))
        if not response.ok:
            raise Stop(error(f"Fireworks accounts request failed (HTTP {response.status})"))
        for account in dig(response.data, "accounts") or []:
            names = [dig(account, field) for field in ("accountId", "id", "name")]
            name = next((value.strip() for value in names if isinstance(value, str) and value.strip()), "")
            parts = [part for part in name.split("/") if part]
            slug = parts[-1] if parts else ""
            if slug and valid_slug(slug):
                slugs.add(slug)
        token = dig(response.data, "nextPageToken")
        token = token.strip() if isinstance(token, str) else ""
        if not token or token in seen:
            break
        seen.add(token)
    return sorted(slugs)


def choose(slugs: list[str], configured: str) -> str:
    if not slugs:
        if configured:
            raise Stop(error(f"Fireworks account '{configured}' is not visible to this API key"))
        raise Stop(error("No Fireworks accounts are visible to this API key"))
    if len(slugs) != 1:
        raise Stop(error("The Fireworks key sees several accounts; set accountId in providers.json"))
    return slugs[0]


def summary(ctx: Context, key: str, slug: str) -> tuple[float, str | None] | None:
    """The summed rated spend and its currency (None: no rated items); None on 404."""
    end = ctx.now().replace(microsecond=0)
    start = end - timedelta(days=30)
    stamp = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    response = checked(ctx.get(
        f"{BASE}/{quote(slug, safe='')}/billing/summary",
        bearer=key,
        params={"startTime": stamp(start), "endTime": stamp(end)},
        timeout=15,
    ))
    if response.status == 404:
        return None
    if not isinstance(response.data, dict):
        raise Stop(error("Fireworks answered without a billing summary"))
    currency: str | None = None
    total = 0.0
    for item in response.data.get("lineItems") or []:
        cost = dig(item, "totalCost")
        units = num(dig(cost, "units"), allow_negative=True)
        nanos = num(dig(cost, "nanos"), allow_negative=True)
        code = dig(cost, "currencyCode")
        if units is None or nanos is None or not isinstance(code, str) or not code.strip():
            continue
        code = code.strip()
        if currency is None:
            currency = code
        if code == currency:
            total += units + nanos / 1e9
    return total, currency


def spend_detail(total: float, currency: str | None) -> str:
    if currency is None:
        return "No spend in the last 30 days"
    amount = usd(total) if currency.upper() == "USD" else f"{total:,.2f} {currency.upper()}"
    return f"{amount} last 30 days"


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("FIREWORKS_API_KEY", "FIREWORKS_KEY"))
    if not key:
        return None
    configured = str(ctx.setting("accountId", ("FIREWORKS_ACCOUNT_SLUG",), "")).strip()
    if configured and not valid_slug(configured):
        return error("The Fireworks accountId is not a valid account slug")
    try:
        slug = configured or choose(accounts(ctx, key), "")
        usage = summary(ctx, key, slug)
        if usage is None and configured:
            # A stale or guessed slug: rediscover rather than report a 404.
            slug = choose(accounts(ctx, key), configured)
            usage = summary(ctx, key, slug)
        elif usage is not None and usage[1] is None and configured and slug not in accounts(ctx, key):
            choose([], configured)
        if usage is None:
            return error("Fireworks billing summary returned HTTP 404")
    except Stop as stop:
        return stop.record
    return ok(detail=spend_detail(*usage))
