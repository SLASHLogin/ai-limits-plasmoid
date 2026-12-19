# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's huggingface.ts (https://github.com/steipete/CodexBar, MIT).
"""Hugging Face: month-to-date Inference Providers charges, ZeroGPU quota, prepaid credits.

The access token is the configured one, HF_TOKEN, or the one `hf auth login`
saved. Charges are gross usage less the included amount, as Hugging Face's
billing page shows them; they become a window only against a configured
spending limit. The prepaid credit wallet is on the billing web page only, so
it is read when a huggingface.co session cookie is available, and kept only
when that session and the token resolve to the same user.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

from ._sdk import Context, balance, dig, error, failure, forbidden, money, month_start, num, ok, unauthenticated, window

SPEC = {
    "id": "huggingface",
    "name": "Hugging Face",
    "shortName": "H",
    "symbol": "huggingface-symbolic.svg",
    "url": "https://huggingface.co/settings/billing",
    "defaultDetail": "Sign in with `hf auth login` or add a Hugging Face token",
    "auth": "api",
    "setup": "apiKey in providers.json, HF_TOKEN / HUGGING_FACE_HUB_TOKEN, or the token `hf auth login` saved "
             "(~/.cache/huggingface/token); a fine-grained token needs Billing read. Optional huggingface.co "
             "cookie for the prepaid credit balance",
    "source": "GET https://huggingface.co/api/settings/billing/usage-v2 and /api/spaces/zero-gpu/quota; "
              "/settings/billing with a session cookie for credits",
    "values": "Inference Providers charges this month (USD, against the spending limit if set), "
              "ZeroGPU quota, prepaid credits",
    "icon": {"from": "Lobe Icons huggingface.svg", "license": "MIT", "mark": "Hugging Face logo",
             "owner": "Hugging Face, Inc."},
}

BASE = "https://huggingface.co"
DIV = re.compile(r"<div\b[^>]*>", re.IGNORECASE)
PROPS = re.compile(r"""\bdata-props\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)


def cleaned(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().splitlines()[0].strip() if value.strip() else ""
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text or None


def token(ctx: Context) -> str | None:
    configured = cleaned(ctx.setting("apiKey", ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")))
    if configured:
        return configured
    path = ctx.env.get("HF_TOKEN_PATH", "").strip()
    if path:
        return cleaned(ctx.read_text(ctx.path(path)))
    hf_home = ctx.env.get("HF_HOME", "").strip()
    if hf_home:
        return cleaned(ctx.read_text(ctx.path(hf_home) / "token"))
    return cleaned(ctx.read_text(ctx.cache_home / "huggingface" / "token"))


def nonnegative(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return num(value)


def user_id(profile: Any) -> str | None:
    if dig(profile, "type") == "user" and isinstance(dig(profile, "id"), str) and profile["id"].strip():
        return profile["id"]
    return None


def zero_gpu(ctx: Context, key: str) -> dict[str, Any] | None:
    response = ctx.get(f"{BASE}/api/spaces/zero-gpu/quota", bearer=key, timeout=4)
    if not response.ok or not isinstance(response.data, dict):
        return None
    total = nonnegative(response.data.get("base"))
    remaining = nonnegative(response.data.get("current"))
    if not total or remaining is None:
        return None
    used = max(0.0, total - remaining)
    return window("zerogpu", "ZeroGPU", used_percent=used / total * 100, reset_at=response.data.get("resetsAt"))


def wallet_amount(page: str) -> float | None:
    """The prepaid balance from the billing page's data-props, or None if absent or ambiguous."""
    current: list[Any] = []
    legacy: list[Any] = []
    for tag in DIV.findall(page):
        match = PROPS.search(tag)
        if not match:
            continue
        try:
            payload = json.loads(html.unescape(next(group for group in match.groups() if group is not None)))
        except (ValueError, StopIteration):
            continue
        if not isinstance(payload, dict):
            continue
        entity = payload.get("entity")
        if isinstance(entity, dict) and "currentBalanceUsd" in entity:
            if entity.get("type") != "user":
                return None
            current.append(entity["currentBalanceUsd"])
        if "invoiceCreditsCents" in payload:
            legacy.append(payload["invoiceCreditsCents"])
    if current:
        return nonnegative(current[0]) if len(current) == 1 else None
    if len(legacy) == 1:
        cents = nonnegative(legacy[0])
        return cents / 100 if cents is not None and float(cents).is_integer() else None
    return None


def credits(ctx: Context, key: str) -> tuple[float | None, str | None]:
    """(prepaid balance, plan) when a browser session for the same user is available."""
    cookie = ctx.cookie(["huggingface.co"], required=("token",))
    if not cookie:
        return None, None
    whoami = ctx.get(f"{BASE}/api/whoami-v2", bearer=key, timeout=4)
    profile = whoami.data if whoami.ok else None
    pro = dig(profile, "isPro")
    plan = ("PRO" if pro else "Free") if isinstance(pro, bool) else None
    owner = user_id(profile)
    if owner is None:
        return None, plan
    page = ctx.get(f"{BASE}/settings/billing", headers={"Cookie": cookie, "Accept": "text/html"}, timeout=4)
    if not page.ok or "text/html" not in (page.header("Content-Type") or "").lower():
        return None, plan
    amount = wallet_amount(page.text)
    if amount is None:
        return None, plan
    # Display names on the page prove nothing; the session must resolve to the token's user.
    session = ctx.get(f"{BASE}/api/whoami-v2", headers={"Cookie": cookie}, timeout=4)
    if not session.ok or user_id(session.data) != owner:
        return None, plan
    return amount, plan


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = token(ctx)
    if not key:
        return None
    now = ctx.now()
    response = ctx.get(
        f"{BASE}/api/settings/billing/usage-v2",
        bearer=key,
        params={"startDate": int(month_start(now).timestamp()), "endDate": int(now.timestamp())},
        timeout=15,
    )
    if response.status == 401 and not response.error:
        return unauthenticated("Hugging Face rejected the token; check that it is valid and not expired")
    if response.status == 403 and not response.error:
        return forbidden("The token lacks billing access; use a read token or enable Billing read")
    if not response.ok:
        return failure(response, "Hugging Face billing request")
    inference = dig(response.data, "usage", "inferenceProviders")
    gross = nonnegative(dig(inference, "usedNanoUsd"))
    included = nonnegative(dig(inference, "includedNanoUsd"))
    if gross is None or included is None:
        return error("Hugging Face billing response format changed")
    billable = max(0.0, gross - included) / 1e9
    limit = (nonnegative(dig(inference, "limitNanoUsd")) or 0) / 1e9

    spend_window = window("spend", "Month", used=billable, limit=limit, currency="USD") if limit > 0 else None
    wallet, plan = credits(ctx, key)
    detail = f"{money(billable)} this month"
    if plan:
        detail = f"{plan} · {detail}"
    return ok(
        [zero_gpu(ctx, key), spend_window],
        balances=[balance("credits", "Credits", wallet, "USD") if wallet is not None else None],
        detail=detail,
    )
