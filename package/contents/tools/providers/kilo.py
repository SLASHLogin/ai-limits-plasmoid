# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's KiloUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Kilo: the account's credit blocks and the Kilo Pass allowance.

One tRPC batch to app.kilo.ai reads user.getCreditBlocks, kiloPass.getState,
and user.getAutoTopUpPaymentMethod. The bearer is an API key, or the session
`kilo auth login` keeps in ~/.local/share/kilo/auth.json; as in CodexBar's
auto mode, a missing or rejected API key falls back to that session.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from ._sdk import Context, error, failure, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "kilo",
    "name": "Kilo",
    "shortName": "KL",
    "symbol": "kilo-symbolic.svg",
    "url": "https://app.kilo.ai/usage",
    "defaultDetail": "Add a Kilo API key or run kilo auth login to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or KILO_API_KEY, or `kilo auth login` (~/.local/share/kilo/auth.json); "
             "optional organizationId",
    "source": "GET https://app.kilo.ai/api/trpc/user.getCreditBlocks,kiloPass.getState,"
              "user.getAutoTopUpPaymentMethod (tRPC batch)",
    "values": "Credit balance against the credits bought (USD), Kilo Pass allowance with its renewal, plan",
    "icon": {"from": "Lobe Icons kilocode.svg", "license": "MIT", "mark": "Kilo Code logo", "owner": "Kilo Code, Inc."},
}

API_URL = "https://app.kilo.ai/api/trpc"
PROCEDURES = ("user.getCreditBlocks", "kiloPass.getState", "user.getAutoTopUpPaymentMethod")
TIERS = {"tier_19": "Starter", "tier_49": "Pro", "tier_199": "Expert"}


class Rejected(Exception):
    pass


# --- lookup helpers (CodexBar searches two nested levels breadth-first) -------


def contexts(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    found = [payload]
    start = 0
    for _ in range(2):
        end = len(found)
        for item in found[start:end]:
            for value in item.values():
                if isinstance(value, dict):
                    found.append(value)
                elif isinstance(value, list):
                    found.extend(entry for entry in value if isinstance(entry, dict))
        start = end
    return found


def first(keys: tuple[str, ...], where: list[dict[str, Any]], parse: Callable[[Any], Any]) -> Any:
    for item in where:
        for key in keys:
            if key in item:
                value = parse(item[key])
                if value is not None:
                    return value
    return None


def number(value: Any) -> float | None:
    parsed = num(value, allow_negative=True)
    return None if parsed is None else float(parsed)


def text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    lowered = value.strip().lower() if isinstance(value, str) else ""
    if lowered in {"true", "1", "yes", "enabled", "on"}:
        return True
    if lowered in {"false", "0", "no", "disabled", "off"}:
        return False
    return None


def money(cents: tuple[str, ...], milli: tuple[str, ...], plain: tuple[str, ...], where: list[dict[str, Any]]) -> float | None:
    value = first(cents, where, number)
    if value is not None:
        return value / 100
    value = first(milli, where, number)
    if value is not None:
        return value / 1_000_000
    return first(plain, where, number)


# --- response parsing ------------------------------------------------------


def entries(root: Any) -> dict[int, dict[str, Any]]:
    if isinstance(root, list):
        return {index: entry for index, entry in enumerate(root[:len(PROCEDURES)]) if isinstance(entry, dict)}
    if isinstance(root, dict):
        if "result" in root or "error" in root:
            return {0: root}
        indexed = {int(key): value for key, value in root.items()
                   if isinstance(key, str) and key.isdigit() and isinstance(value, dict)}
        if indexed:
            return {key: value for key, value in indexed.items() if key < len(PROCEDURES)}
    raise ValueError("unexpected tRPC batch shape")


def payload(entry: dict[str, Any] | None) -> Any:
    if entry is None:
        return None
    problem = entry.get("error")
    if isinstance(problem, dict):
        words = " ".join(str(part).lower() for part in (
            (problem.get("json") or {}).get("data", {}).get("code") if isinstance(problem.get("json"), dict) else None,
            (problem.get("data") or {}).get("code") if isinstance(problem.get("data"), dict) else None,
            problem.get("code"),
            (problem.get("json") or {}).get("message") if isinstance(problem.get("json"), dict) else None,
            problem.get("message"),
        ) if part)
        if "unauthorized" in words or "forbidden" in words:
            raise Rejected()
        raise ValueError("tRPC error payload")
    result = entry.get("result")
    if not isinstance(result, dict):
        return None
    data = result.get("data")
    if isinstance(data, dict):
        return data.get("json", data)
    return result.get("json")


def credit_fields(where: list[dict[str, Any]]) -> tuple[float | None, float | None, float | None, bool]:
    """(used, total, remaining, in USD) of the credit blocks."""
    blocks = first(("creditBlocks",), where, lambda value: value if isinstance(value, list) else None)
    if blocks is not None:
        total = remaining = None
        for block in blocks:
            if not isinstance(block, dict):
                continue
            amount = number(block.get("amount_mUsd"))
            if amount is not None:
                total = (total or 0) + amount / 1_000_000
            left = number(block.get("balance_mUsd"))
            if left is not None:
                remaining = (remaining or 0) + left / 1_000_000
        if total is not None or remaining is not None:
            total = None if total is None else max(0.0, total)
            remaining = None if remaining is None else max(0.0, remaining)
            used = max(0.0, total - remaining) if total is not None and remaining is not None else None
            return used, total, remaining, True

    nested = [item for item in (first(("blocks",), where, lambda v: v if isinstance(v, list) else None) or [])
              if isinstance(item, dict)]
    used = first(("used", "usedCredits", "consumed", "spent", "creditsUsed"), nested, number)
    if used is None:
        used = first(("used", "usedCredits", "creditsUsed", "consumed", "spent"), where, number)
    ordered = nested + where if nested else where
    total = first(("total", "totalCredits", "creditsTotal", "limit"), ordered, number)
    remaining = first(("remaining", "remainingCredits", "creditsRemaining"), ordered, number)
    if total is None and used is not None and remaining is not None:
        total = used + remaining
    if used is None and total is None and remaining is None:
        amount = first(("totalBalance_mUsd",), where, number)
        if amount is not None:
            left = amount / 1_000_000 if amount > 0 else 0.0
            return 0.0, left, left, True
    return used, total, remaining, False


def pass_fields(data: Any) -> dict[str, Any]:
    subscription = None
    if isinstance(data, dict):
        if isinstance(data.get("subscription"), dict):
            subscription = data["subscription"]
        elif "subscription" not in data and any(key in data for key in (
                "currentPeriodUsageUsd", "currentPeriodBaseCreditsUsd", "currentPeriodBonusCreditsUsd", "tier")):
            subscription = data
    if subscription is not None:
        used = number(subscription.get("currentPeriodUsageUsd"))
        base = number(subscription.get("currentPeriodBaseCreditsUsd"))
        bonus = max(0.0, number(subscription.get("currentPeriodBonusCreditsUsd")) or 0.0)
        reset = None
        for key in ("nextBillingAt", "nextRenewalAt", "renewsAt", "renewAt"):
            reset = iso(subscription.get(key))
            if reset:
                break
        tier = text(subscription.get("tier"))
        return {
            "plan": TIERS.get(tier, tier) if tier else "Kilo Pass",
            "used": None if used is None else max(0.0, used),
            "total": None if base is None else max(0.0, base) + bonus,
            "reset": reset,
        }
    if isinstance(data, dict) and "subscription" in data:
        return {"plan": None, "used": None, "total": None, "reset": None}

    where = contexts(data)
    total = money(("amountCents", "totalCents", "planAmountCents", "monthlyAmountCents", "limitCents",
                   "includedCents", "valueCents"),
                  ("amount_mUsd", "total_mUsd", "planAmount_mUsd", "limit_mUsd", "included_mUsd", "value_mUsd"),
                  ("amount", "total", "limit", "included", "value", "creditsTotal", "totalCredits", "planAmount"),
                  where)
    used = money(("usedCents", "spentCents", "consumedCents", "usedAmountCents", "consumedAmountCents"),
                 ("used_mUsd", "spent_mUsd", "consumed_mUsd", "usedAmount_mUsd"),
                 ("used", "spent", "consumed", "usage", "creditsUsed", "usedAmount", "consumedAmount"), where)
    remaining = money(("remainingCents", "remainingAmountCents", "availableCents", "leftCents", "balanceCents"),
                      ("remaining_mUsd", "available_mUsd", "left_mUsd", "balance_mUsd"),
                      ("remaining", "available", "left", "balance", "creditsRemaining", "remainingAmount",
                       "availableAmount"), where)
    if total is None and used is not None and remaining is not None:
        total = used + remaining
    if used is None and total is not None and remaining is not None:
        used = max(0.0, total - remaining)
    reset = first(("resetAt", "resetsAt", "nextResetAt", "renewAt", "renewsAt", "nextRenewalAt",
                   "currentPeriodEnd", "periodEndsAt", "expiresAt", "expiryAt"), where, iso)
    plan = first(("planName", "tier", "tierName", "passName", "subscriptionName"), where, text)
    if plan is None:
        for path in (("plan", "name"), ("subscription", "plan", "name"), ("subscription", "name"),
                     ("pass", "name"), ("state", "name"), ("state",)):
            for item in where:
                value: Any = item
                for step in path:
                    value = value.get(step) if isinstance(value, dict) else None
                if text(value):
                    plan = text(value)
                    break
            if plan:
                break
    if plan is None:
        name = first(("name",), where, text)
        plan = name if name and "pass" in name.lower() else None
    return {"plan": plan, "used": used, "total": total, "reset": reset}


def auto_top_up(credit_where: list[dict[str, Any]], data: Any) -> str | None:
    where = contexts(data)
    enabled = first(("enabled", "isEnabled", "active"), where, flag)
    if enabled is None:
        status = (first(("status",), where, text) or "").lower()
        enabled = True if status in {"enabled", "active", "on"} else False if status in {
            "disabled", "inactive", "off", "none"} else None
    if enabled is None:
        enabled = first(("autoTopUpEnabled",), credit_where, flag)
    if enabled is None:
        return None
    if not enabled:
        return "Auto top-up: off"
    method = first(("paymentMethod", "paymentMethodType", "method", "cardBrand"), where, text)
    if method is None:
        amount = money(("amountCents",), (), ("amount", "topUpAmount", "amountUsd"), where)
        if amount is not None and amount > 0:
            method = f"${amount:g}"
    return f"Auto top-up: {method or 'enabled'}"


def parse(root: Any) -> dict[str, Any]:
    by_index = entries(root)
    credit_where = contexts(payload(by_index.get(0)))
    used, total, remaining, usd = credit_fields(credit_where)
    plan = pass_fields(payload(by_index.get(1)))
    try:
        top_up = auto_top_up(credit_where, payload(by_index.get(2)))
    except (Rejected, ValueError):
        top_up = auto_top_up(credit_where, None)

    currency = "USD" if usd else None
    credits = None
    if total is not None and total > 0:
        credits = window("credits", "Credits", used=used, remaining=remaining if used is None else None,
                         limit=total, currency=currency)
    elif total is not None and used is not None:
        # A zero-total window is exhausted.
        credits = window("credits", "Credits", used_percent=100)
    kilo_pass = None
    if plan["total"] is not None and plan["used"] is not None:
        if plan["total"] > 0:
            kilo_pass = window("pass", "Pass", used=min(plan["used"], plan["total"]), limit=plan["total"],
                               reset_at=plan["reset"], currency="USD")
        else:
            kilo_pass = window("pass", "Pass", used_percent=100, reset_at=plan["reset"])
    detail = " · ".join(part for part in (plan["plan"], top_up) if part) or None
    return ok([credits, kilo_pass], detail=detail)


def session_token(ctx: Context) -> str | None:
    data = ctx.read_json("~/.local/share/kilo/auth.json")
    return text(data["kilo"].get("access")) if isinstance(data, dict) and isinstance(data.get("kilo"), dict) else None


def request(ctx: Context, token: str) -> Any:
    query = {"batch": "1", "input": json.dumps({str(i): {"json": None} for i in range(len(PROCEDURES))},
                                                separators=(",", ":"))}
    headers = {}
    organization = text(ctx.setting("organizationId"))
    if organization and not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in organization):
        headers["X-KILOCODE-ORGANIZATIONID"] = organization
    return ctx.get(f"{API_URL}/{','.join(PROCEDURES)}", bearer=token, params=query, headers=headers, timeout=15)


def fetch(ctx: Context) -> dict[str, Any] | None:
    api_key = ctx.secret("apiKey", env=("KILO_API_KEY",))
    candidates = [token for token in (api_key, session_token(ctx)) if token]
    if not candidates:
        return None
    # An unauthorized API key falls back to the CLI session (CodexBar's auto mode).
    for token in dict.fromkeys(candidates):
        response = request(ctx, token)
        if response.status in (401, 403):
            continue
        if not response.ok:
            return failure(response, "Kilo usage request")
        try:
            return parse(response.data)
        except Rejected:
            continue
        except ValueError:
            return error("Could not parse the Kilo usage response")
    return unauthenticated("Kilo rejected the credential; refresh KILO_API_KEY or run kilo auth login")
