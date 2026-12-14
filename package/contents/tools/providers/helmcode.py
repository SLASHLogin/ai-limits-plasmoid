# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's helmcode.ts (https://github.com/steipete/CodexBar, MIT).
"""Helmcode: dashboard quotas for Helmcode Cloud and NaN Builders.

/api/usage/credits answers first; an enabled credit plan replaces the token
quotas entirely (NaN froze those when it switched to credits). Otherwise
/api/usage/quota lists per-model token caps; rolling tiers count only when
/api/billing reports a premium subscription. Helmcode Cloud adds a prepaid
balance from /api/billing/credits, in micros.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ._c1 import cookie_header, cookie_source
from ._sdk import Context, balance, error, failure, num, ok, period_label, rate_limited, unauthenticated, window

SPEC = {
    "id": "helmcode",
    "name": "Helmcode",
    "shortName": "H",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://cloud.helmcode.com/dashboard",
    "defaultDetail": "Sign in to cloud.helmcode.com or cloud.nan.builders",
    "auth": "web",
    "setup": "cookie in providers.json (dashboard Cookie header) with region \"helmcode\" (default) or "
             "\"nanBuilders\", or browser cookies (Cloud first, then NaN)",
    "source": "GET https://cloud-api.helmcode.com/api/usage/credits, /api/usage/quota, /api/billing "
              "(or cloud-api.nan.builders)",
    "values": "Plan credits, or per-model token quotas; Cloud prepaid balance",
    "icon": None,
}

TENANTS = {
    "helmcode": ("helmcode.com", ["cloud-api.helmcode.com", "helmcode.com"], "Helmcode Cloud"),
    "nanBuilders": ("nan.builders", ["nan.builders"], "NaN Builders"),
}


class Invalid(Exception):
    pass


class Rejected(Exception):
    pass


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


def amount(value: Any, name: str, fractional: bool = True) -> float:
    number = num(value)
    if number is None or (not fractional and not float(number).is_integer()):
        raise Invalid(name)
    return number


def sessions(ctx: Context) -> list[tuple[str, str, str]]:
    """(domain, tenant name, Cookie header); a pasted header goes to one tenant only."""
    if cookie_source(ctx) == "off":
        return []
    if ctx.config.get("cookie"):
        region = "nanBuilders" if str(ctx.config.get("region", "")).strip() == "nanBuilders" else "helmcode"
        domain, domains, name = TENANTS[region]
        header = cookie_header(ctx, domains)
        return [(domain, name, header)] if header else []
    found = []
    for domain, domains, name in TENANTS.values():
        header = ctx.cookie(domains)
        if header:
            found.append((domain, name, header))
    return found


def credit_plan(credits: dict[str, Any]) -> tuple[list[Any], list[Any], str | None]:
    allowance = amount(credits.get("allowanceCredits"), "allowanceCredits")
    used = amount(credits.get("usedCredits"), "usedCredits")
    if allowance <= 0:
        raise Invalid("allowanceCredits")
    end = credits.get("periodEnd") if isinstance(credits.get("periodEnd"), str) else None
    windows = [window("credits", "Credits", used=used, limit=allowance, reset_at=end)]
    balances = []
    if credits.get("packCredits") is not None:
        balances.append(balance("pack", "Top-up", amount(credits["packCredits"], "packCredits"), unit="credits"))
    return windows, balances, "Paused during grace period" if credits.get("frozen") is True else None


def month_after(period_start: str) -> str | None:
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:T|$)", period_start)
    if not match or not 1 <= int(match.group(2)) <= 12 or not 1 <= int(match.group(3)) <= 31:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc).isoformat()


def model_windows(quota: dict[str, Any], premium: bool) -> list[Any]:
    if not isinstance(quota.get("periodStart"), str) or not isinstance(quota.get("models"), list):
        raise Invalid("periodStart or models")
    fallback = month_after(quota["periodStart"])
    rows = []
    for row in quota["models"]:
        if not isinstance(row, dict) or not isinstance(row.get("model"), str) or not row["model"].strip():
            raise Invalid("model")
        cap = amount(row.get("cap"), "cap", fractional=False)
        used = amount(row.get("tokensUsed"), "tokensUsed", fractional=False)
        hours = None if row.get("windowHours") is None else amount(row["windowHours"], "windowHours", fractional=False)
        if hours is not None and not 1 <= hours <= 8760:
            raise Invalid("windowHours")
        if cap <= 0 or (hours is not None and not premium):
            continue
        reset = row.get("periodEnd") if isinstance(row.get("periodEnd"), str) else fallback
        label = row["model"].strip() if hours is None else f"{row['model'].strip()} {period_label(hours * 60)}"
        rows.append((used / cap, row["model"], window(f"model-{row['model']}", label, used=used, limit=cap, reset_at=reset)))
    rows.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in rows]


def fetch(ctx: Context) -> dict[str, Any] | None:
    candidates = sessions(ctx)
    if not candidates:
        return None
    rejected = False
    for domain, tenant, cookie in candidates:
        headers = {"Cookie": cookie, "Origin": f"https://cloud.{domain}", "Referer": f"https://cloud.{domain}/dashboard"}

        def get(path: str, timeout: float = 8, allow_missing: bool = False) -> Any:
            response = ctx.get(f"https://cloud-api.{domain}{path}", headers=headers, timeout=timeout)
            if response.status in (401, 403) or 300 <= response.status < 400:
                raise Rejected()
            if response.status == 429:
                raise Failed(rate_limited("Helmcode rate limit reached"))
            if allow_missing and response.status == 404:
                return None
            if not response.ok:
                raise Failed(failure(response, "Helmcode dashboard request"))
            if not isinstance(response.data, dict):
                raise Invalid("expected object")
            return response.data

        def optional(path: str) -> dict[str, Any] | None:
            response = ctx.get(f"https://cloud-api.{domain}{path}", headers=headers, timeout=2)
            return response.data if response.status == 200 and isinstance(response.data, dict) else None

        try:
            credits = get("/api/usage/credits", allow_missing=True)
            if credits is not None and not isinstance(credits.get("enabled"), bool):
                raise Invalid("enabled")
            if credits and credits["enabled"]:
                windows, balances, note = credit_plan(credits)
                return ok(windows, balances=balances, detail=note or tenant)
            quota = get("/api/usage/quota")
            billing = optional("/api/billing")
            premium = isinstance((billing or {}).get("subscription"), dict) and billing["subscription"].get("premium") is True
            windows = model_windows(quota, premium)
            balances = []
            if domain == "helmcode.com":
                prepaid = optional("/api/billing/credits") or {}
                micros = prepaid.get("balanceMicros")
                currency = "EUR" if prepaid.get("currency") is None else str(prepaid.get("currency")).upper()
                if isinstance(micros, int) and not isinstance(micros, bool) and re.fullmatch(r"[A-Z]{3}", currency):
                    balances.append(balance("prepaid", "Prepaid", max(0, micros / 1e6), currency))
            return ok(windows, balances=balances, detail=tenant)
        except Rejected:
            rejected = True
            continue
        except Failed as problem:
            return problem.record
        except Invalid as problem:
            return error(f"Helmcode quota response format changed: {problem}")
    if rejected:
        return unauthenticated("Helmcode dashboard session expired; sign in again")
    return None
