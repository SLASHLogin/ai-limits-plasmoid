# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's aiand.ts (https://github.com/steipete/CodexBar, MIT).
"""ai&: the organization's spend over the last 30 days.

ai& bills prepaid credits with no quota windows, and its public API does not
expose the remaining balance; the documented request-log API is the only one
that reports cost. GET /logs?range=30days is followed through its
next_after/next_after_id cursors for at most 10 pages (1,000 requests),
summing each row's decimal `cost` exactly in the rows' own billing currency.
A capped sum is labelled partial.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from ._sdk import Context, error, failure, ok

SPEC = {
    "id": "aiand",
    "name": "ai&",
    "shortName": "A",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.aiand.com",
    "defaultDetail": "Add an ai& API key to read spend",
    "auth": "api",
    "setup": "apiKey in providers.json, or AIAND_API_KEY",
    "source": "GET https://api.aiand.com/logs?range=30days (paginated, costs summed)",
    "values": "Organization spend over the last 30 days",
    "icon": None,
}

URL = "https://api.aiand.com/logs"
MAX_PAGES = 10
DECIMAL = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class Invalid(Exception):
    pass


def optional_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Invalid
    return value


def decimal(raw: str) -> Decimal | None:
    if not DECIMAL.match(raw.strip()):
        return None
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        return None
    exponent = value.as_tuple().exponent
    return value if isinstance(exponent, int) and -128 <= exponent <= 128 else None


def spend_text(total: Decimal, currency: str) -> str:
    if currency == "USD":
        return f"${total:,.2f}"
    if currency == "JPY":
        return f"¥{total:,.0f}"
    return f"{total:,.2f} {currency}"


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("AIAND_API_KEY",))
    if not key:
        return None
    after = after_id = currency = None
    total = Decimal(0)
    complete = False
    try:
        for _ in range(MAX_PAGES):
            params: dict[str, Any] = {"range": "30days", "limit": 100}
            if after is not None and after_id is not None:
                params.update(after=after, after_id=after_id)
            response = ctx.get(URL, bearer=key, params=params, timeout=15)
            if response.status == 402:
                return error("ai& reports the organization is out of credits; top up at console.aiand.com")
            if not response.ok:
                return failure(response, "ai& logs request")
            data = response.data
            if not isinstance(data, dict) or not isinstance(data.get("data"), list) \
                    or (data.get("has_more") is not None and not isinstance(data.get("has_more"), bool)):
                raise Invalid
            after, after_id = optional_text(data.get("next_after")), optional_text(data.get("next_after_id"))
            for row in data["data"]:
                if not isinstance(row, dict):
                    raise Invalid
                raw, code = optional_text(row.get("cost")), optional_text(row.get("currency"))
                cost = decimal(raw) if raw is not None else None
                code = code.strip().upper() if code else None
                if cost is None or not code:
                    continue
                # Rows that disagree with the newest row's currency are left out, never converted.
                currency = currency or code
                if code == currency:
                    total += cost
            if not data.get("has_more"):
                complete = True
                break
            # Both cursors are required; never turn a truncated window into an exact total.
            if after is None or after_id is None:
                break
    except Invalid:
        return error("Could not parse ai& usage: invalid logs payload")

    if currency is None:
        return ok(detail="No requests in the last 30 days")
    period = "last 30 days" if complete else "last 30 days (partial)"
    return ok(detail=f"{spend_text(total, currency)} {period}")
