# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's longcat.js (https://github.com/steipete/CodexBar, MIT).
"""LongCat: the token pack and pending fuel packs of a longcat.chat session.

The web console needs a signed-in longcat.chat cookie. /api/v1/user-current
validates the session; the token-pack summary's active lot is the primary
quota, and the legacy tokenUsage aggregate is only a fallback because it can
report stale zeros for token-pack accounts. Pending fuel packs are summed
into a second window that resets at the nearest expiry.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ._sdk import Context, Response, error, failure, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "longcat",
    "name": "LongCat",
    "shortName": "L",
    "symbol": "longcat-symbolic.svg",
    "url": "https://longcat.chat/platform/usage",
    "defaultDetail": "Paste a longcat.chat session cookie to read usage",
    "auth": "web",
    "setup": "cookie in providers.json (longcat.chat Cookie header), or LONGCAT_MANUAL_COOKIE, "
             "or browser cookie import",
    "source": "longcat.chat /api/v1/user-current, token-packs/summary, tokenUsage, pending-fuel-packages",
    "values": "Token pack used/total and pending fuel packs with nearest expiry",
    "icon": {"from": "Lobe Icons longcat.svg", "license": "MIT", "mark": "LongCat logo", "owner": "Meituan"},
}

BASE = "https://longcat.chat"
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Origin": BASE,
    "Referer": f"{BASE}/platform/usage",
    "Accept-Language": "en-US,en;q=0.9",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
}
EXPIRED = "LongCat session is invalid or expired; sign in again"


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


def unwrap(response: Response, path: str) -> dict[str, Any]:
    if response.status in (401, 403) or 300 <= response.status < 400:
        raise Failed(unauthenticated(EXPIRED))
    if not response.ok:
        raise Failed(failure(response, f"LongCat {path}"))
    envelope = response.data
    if not isinstance(envelope, dict):
        raise Failed(error("Invalid LongCat response: not a JSON object"))
    if "code" in envelope:
        code = num(envelope.get("code"), allow_negative=True)
        if code is None:
            raise Failed(error("Invalid LongCat response: bad code"))
        code = int(code)
        if code in (401, 403):
            raise Failed(unauthenticated(EXPIRED))
        if code not in (0, 200):
            message = envelope.get("message") or envelope.get("msg") or f"LongCat code {code}"
            raise Failed(error(str(message)[:80]))
    data = envelope.get("data", envelope) if "data" in envelope else envelope
    if not isinstance(data, dict):
        raise Failed(error("Invalid LongCat response: data was not an object"))
    return data


def expiry(value: Any) -> str | None:
    number = num(value)
    if number is not None and number > 1_000_000_000:
        return iso(number)
    if isinstance(value, str):
        try:
            # The console's legacy "YYYY-MM-DD HH:MM:SS" is local time.
            return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").astimezone(timezone.utc).isoformat()
        except ValueError:
            return iso(value)
    return None


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["longcat.chat", "www.longcat.chat"], env=("LONGCAT_MANUAL_COOKIE",))
    if not cookie:
        return None
    headers = dict(HEADERS, Cookie=cookie)

    def request(path: str, post: bool = False) -> dict[str, Any]:
        if post:
            response = ctx.post(f"{BASE}{path}", headers=headers, json_body={})
        else:
            response = ctx.get(f"{BASE}{path}", headers=headers)
        return unwrap(response, path)

    def optional(path: str, post: bool = False) -> dict[str, Any] | None:
        try:
            return request(path, post)
        except Failed:
            return None

    try:
        request("/api/v1/user-current")
        summary = optional("/api/pay/quota/metering/token-packs/summary", post=True)
        lot = summary.get("currentLot") if isinstance(summary, dict) else None
        lot = lot if isinstance(lot, dict) else {}
        if str(lot.get("status", "")).upper() == "ACTIVE" and (num(lot.get("totalToken")) or 0) > 0:
            total = num(lot.get("totalToken"))
            used = num(lot.get("consumedToken")) or 0
        else:
            payload = request("/api/lc-platform/v1/tokenUsage")
            usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else payload
            total = num(usage.get("totalToken"))
            if total is None:
                return error("Invalid LongCat response: tokenUsage was missing totalToken")
            used = num(usage.get("usedToken"))
            if used is None:
                available = num(usage.get("availableToken"))
                used = max(0, total - (total if available is None else available))
        fuel = optional("/api/lc-platform/v1/pending-fuel-packages")
    except Failed as failed:
        return failed.record

    fuel_total = num(fuel.get("totalQuota")) if isinstance(fuel, dict) else None
    remaining, saw_remaining, reset = 0, False, None
    packs = fuel.get("list") if isinstance(fuel, dict) and isinstance(fuel.get("list"), list) else []
    for pack in packs:
        if not isinstance(pack, dict):
            continue
        available = num(pack.get("availableToken"))
        if available is not None:
            remaining += available
            saw_remaining = True
        expires = expiry(pack.get("expireTime"))
        if expires and (reset is None or expires < reset):
            reset = expires
    if not saw_remaining:
        remaining = fuel_total or 0

    windows = [window("tokens", "Tokens", used=min(used, total) if total else used, limit=total)]
    if fuel_total:
        windows.append(window("fuel", "Fuel pack", remaining=min(remaining, fuel_total), limit=fuel_total, reset_at=reset))
    return ok(windows)
