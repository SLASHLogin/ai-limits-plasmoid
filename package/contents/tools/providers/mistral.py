# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mistral Vibe: monthly API and Vibe Code allowances via browser session cookie.

Mistral exposes a plan's allowances only to an Admin-console browser session
(an HTML page with embedded React Flight budget records, plus the console's
billing.vibeUsage route as a fallback for Vibe Code).
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any

from ._sdk import Context, cookie_pairs, error, num, ok, unauthenticated, unknown, window

SPEC = {
    "id": "mistral",
    "name": "Mistral Vibe",
    "shortName": "M",
    "symbol": "mistral-symbolic.svg",
    "url": "https://admin.mistral.ai/subscriptions",
    "defaultDetail": "Add a Mistral cookie in providers.json to read usage",
    "auth": "web",
    "setup": "cookie in providers.json, from admin.mistral.ai/subscription",
    "source": "GET https://admin.mistral.ai/subscription (with console billing.vibeUsage fallback)",
    "values": "Monthly API and Vibe Code allowances — remaining / budget in EUR",
    "alwaysShow": True,
    "order": 3,
    "icon": {
        "from": "[Lobe Icons](https://github.com/lobehub/lobe-icons), `@lobehub/icons-static-svg`",
        "license": "MIT",
        "mark": "Mistral mark",
        "owner": "Mistral AI",
    },
}

ADMIN_BASE = "https://admin.mistral.ai"
SUBSCRIPTION_PAGE_URL = ADMIN_BASE + "/subscription"
VIBE_USAGE_URL = (
    "https://console.mistral.ai/api-ui/trpc/billing.vibeUsage"
    "?batch=1&input=%7B%220%22%3A%7B%22json%22%3Anull%2C%22meta%22%3A"
    "%7B%22values%22%3A%5B%22undefined%22%5D%2C%22v%22%3A1%7D%7D%7D"
)
# React Flight rows: JSON rows start with "[", text/binary rows with one of
# these length-delimited tags and carry a byte-counted payload that may hold
# fake rows and newlines.
FLIGHT_PUSH_MARKER = b"self.__next_f.push("
FLIGHT_TEXT_TAGS = frozenset(b"TAOoUSsLlGgMmV")


def mistral_timestamp(value: Any) -> str | None:
    """Vendor timestamps arrive as ISO strings (sometimes over-precise) or epochs."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = num(value)
        if number is None:
            return None
        try:
            return datetime.fromtimestamp(float(number), timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    # fromisoformat accepts at most microseconds; vendors send more digits.
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    try:
        return datetime.fromisoformat(text).isoformat()
    except ValueError:
        return value


def _is_hex_digit(byte: int) -> bool:
    return 48 <= byte <= 57 or 65 <= byte <= 70 or 97 <= byte <= 102


def flight_json_container_end(data: bytes, start: int) -> int | None:
    """The end of the JSON array starting at `start`, string-aware."""
    closers: list[int] = []
    in_string = False
    escaped = False
    index = start
    while index < len(data):
        byte = data[index]
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:
                escaped = True
            elif byte == 0x22:
                in_string = False
        elif byte == 0x22:
            in_string = True
        elif byte in (0x5B, 0x7B):
            closers.append(0x5D if byte == 0x5B else 0x7D)
        elif byte in (0x5D, 0x7D):
            if not closers or closers[-1] != byte:
                return None
            closers.pop()
            if not closers:
                return index + 1
        index += 1
    return None


def flight_chunks(html: bytes) -> list[str]:
    """The string payloads of the page's self.__next_f.push([1, "..."]) calls."""
    chunks: list[str] = []
    cursor = 0
    while True:
        marker = html.find(FLIGHT_PUSH_MARKER, cursor)
        if marker == -1:
            return chunks
        start = marker + len(FLIGHT_PUSH_MARKER)
        while start < len(html) and html[start] in b" \t\r\n":
            start += 1
        end = None
        if start < len(html) and html[start:start + 1] == b"[":
            end = flight_json_container_end(html, start)
        if end is not None:
            try:
                array = json.loads(html[start:end])
            except ValueError:
                array = None
            if (
                isinstance(array, list)
                and len(array) >= 2
                and not isinstance(array[0], bool)
                and array[0] == 1
                and isinstance(array[1], str)
            ):
                chunks.append(array[1])
            cursor = end
        else:
            cursor = marker + len(FLIGHT_PUSH_MARKER)


def flight_models(stream: bytes) -> list[Any] | None:
    """The JSON rows of a Flight stream, or None when a row is malformed."""
    models: list[Any] = []
    cursor = 0
    while cursor < len(stream):
        line_end = stream.find(b"\n", cursor)
        if line_end == -1:
            line_end = len(stream)
        line = stream[cursor:line_end]
        colon = line.find(b":")
        if colon <= 0 or not all(_is_hex_digit(byte) for byte in line[:colon]):
            cursor = line_end + 1 if line_end < len(stream) else line_end
            continue
        payload_start = cursor + colon + 1
        tag = stream[payload_start:payload_start + 1]
        if tag in (b"[", b"{"):
            try:
                models.append(json.loads(stream[payload_start:line_end]))
            except ValueError:
                return None
            cursor = line_end + 1 if line_end < len(stream) else line_end
            continue
        if tag and tag[0] in FLIGHT_TEXT_TAGS:
            comma = stream.find(b",", payload_start, line_end)
            length_bytes = stream[payload_start + 1:comma] if comma != -1 else b""
            if (
                comma == -1
                or not length_bytes
                or not all(_is_hex_digit(byte) for byte in length_bytes)
            ):
                return None
            length = int(length_bytes, 16)
            payload = comma + 1
            if length > len(stream) - payload:
                return None
            cursor = payload + length
            continue
        cursor = line_end + 1 if line_end < len(stream) else line_end
    return models


def budget_record(raw: Any) -> dict[str, Any] | None:
    """One api_budget / vibe_budget record, validated, with derived amounts."""
    if not isinstance(raw, dict):
        return None
    percentage = num(raw.get("usage_percentage"))
    limit = num(raw.get("initial_budget"))
    currency = raw.get("currency")
    if (
        percentage is None or not math.isfinite(percentage) or percentage < 0
        or limit is None or not math.isfinite(limit) or limit <= 0
        or not isinstance(currency, str) or not currency.strip()
    ):
        return None
    used = limit * percentage / 100
    if not math.isfinite(used):
        return None
    return {
        "usedPercentage": percentage,
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "currency": currency.strip().upper(),
        "resetAt": mistral_timestamp(raw.get("reset_at")),
    }


def _budget_record_key(budget: dict[str, Any] | None) -> tuple[Any, ...] | None:
    if budget is None:
        return None
    return (budget["usedPercentage"], budget["limit"], budget["currency"], budget["resetAt"])


def _collect_budget_records(value: Any, found: dict[tuple[Any, ...], tuple[Any, Any]]) -> None:
    if isinstance(value, dict):
        budget = value.get("budget")
        if isinstance(budget, dict):
            api = budget_record(budget.get("api_budget"))
            vibe = budget_record(budget.get("vibe_budget"))
            if api is not None or vibe is not None:
                key = (_budget_record_key(api), _budget_record_key(vibe))
                found[key] = (api, vibe)
        for child in value.values():
            _collect_budget_records(child, found)
    elif isinstance(value, list):
        for child in value:
            _collect_budget_records(child, found)


def parse_subscription_budgets(html: str) -> dict[str, Any] | None:
    """Extract the api_budget / vibe_budget pair from the subscription page.

    Exactly one distinct budget record must survive, matching CodexBar's
    parser, so a partial or contradictory page reads as no data rather than a
    wrong number.
    """
    stream = "".join(flight_chunks(html.encode("utf-8"))).encode("utf-8")
    models = flight_models(stream)
    if models is None:
        return None
    found: dict[tuple[Any, ...], tuple[Any, Any]] = {}
    for model in models:
        _collect_budget_records(model, found)
    if len(found) != 1:
        return None
    api, vibe = next(iter(found.values()))
    return {"api": api, "vibe": vibe}


def vibe_usage_fallback(ctx: Context, pairs: dict[str, str]) -> dict[str, Any] | None:
    """The console's billing.vibeUsage route, forwarded only what it needs.

    Only the csrftoken and ory_session_* cookies cross to console.mistral.ai;
    every other admin.mistral.ai cookie stays origin-bound, as in CodexBar.
    """
    csrf = pairs.get("csrftoken", "").strip()
    if not csrf or any(character in csrf for character in ";,\r\n"):
        return None
    console_cookie = "; ".join(
        ["csrftoken=" + csrf]
        + [f"{name}={pairs[name]}" for name in pairs if name.startswith("ory_session_")]
    )
    response = ctx.get(
        VIBE_USAGE_URL,
        headers={
            "Accept": "*/*",
            "Cookie": console_cookie,
            "X-CSRFToken": csrf,
        },
    )
    payload = response.data
    if response.error or response.status != 200 or not isinstance(payload, list) or not payload:
        return None
    first = payload[0]
    result = first.get("result") if isinstance(first, dict) else None
    data = result.get("data") if isinstance(result, dict) else None
    inner = data.get("json") if isinstance(data, dict) else None
    if not isinstance(inner, dict):
        return None
    percentage = num(inner.get("usage_percentage"))
    if percentage is None or not 0 <= percentage <= 100:
        return None
    return window(
        "vibe",
        "Vibe Code",
        used_percent=percentage,
        reset_at=mistral_timestamp(inner.get("reset_at")),
        period="month",
    )


def fetch(ctx: Context) -> dict[str, Any]:
    cookie = ctx.cookie(["admin.mistral.ai"])
    if not cookie:
        return unauthenticated(SPEC["defaultDetail"])
    pairs = cookie_pairs(cookie)
    if not any(name.startswith("ory_session_") for name in pairs):
        return error("Mistral needs an ory_session cookie")

    response = ctx.get(
        SUBSCRIPTION_PAGE_URL,
        headers={
            "Accept": "text/html",
            "Accept-Language": "en-US,en;q=0.9",
            "Cookie": cookie,
            "Referer": SUBSCRIPTION_PAGE_URL,
        },
    )
    if response.error:
        return error("Mistral plan request failed")
    if response.status in (401, 403):
        return unauthenticated("Mistral session expired; paste a fresh cookie")
    if response.status != 200:
        return error("Mistral plan unavailable")

    windows: list[dict[str, Any]] = []
    budgets = parse_subscription_budgets(response.text)
    api = budgets.get("api") if budgets else None
    if api is not None:
        item = window(
            "api",
            "API",
            remaining=api["remaining"],
            limit=api["limit"],
            used=api["used"],
            reset_at=api["resetAt"],
            unit="count",
            period="month",
        )
        if item:
            windows.append(item)

    vibe = budgets.get("vibe") if budgets else None
    if vibe is None:
        vibe_win = vibe_usage_fallback(ctx, pairs)
    else:
        vibe_win = window(
            "vibe",
            "Vibe Code",
            remaining=vibe["remaining"],
            limit=vibe["limit"],
            used=vibe["used"],
            reset_at=vibe["resetAt"],
            unit="count",
            period="month",
        )
    if vibe_win is not None:
        windows.append(vibe_win)

    if not windows:
        return unknown("Mistral returned no allowance")
    return ok(windows, detail="Mistral subscription")
