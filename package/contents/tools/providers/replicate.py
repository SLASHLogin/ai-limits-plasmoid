# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's replicate.ts (https://github.com/steipete/CodexBar, MIT).
"""Replicate: this month's spend and the prepaid credit balance.

Replicate has no usage API for API tokens, so this reads the billing page the
website shows with its session cookie (`sessionid`): the page names the
signed-in user or organization, whose invoices and unused credit come from
two JSON endpoints. There is no spending limit, so no window.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from ._web import session_expired, web_failure
from ._sdk import Context, balance, error, iso, money, ok

SPEC = {
    "id": "replicate",
    "name": "Replicate",
    "shortName": "R",
    "symbol": "replicate-symbolic.svg",
    "url": "https://replicate.com/account/billing",
    "defaultDetail": "Paste a replicate.com Cookie header to read billing",
    "auth": "web",
    "setup": "cookie in providers.json (a Cookie header with sessionid from replicate.com/account/billing), or browser cookies",
    "source": "GET https://replicate.com/account/billing, then /api/{users|organizations}/{name}/invoices and /unused-credit",
    "values": "Spend this month (USD) and prepaid credit balance",
    "icon": {"from": "Lobe Icons replicate.svg", "license": "MIT", "mark": "Replicate logo", "owner": "Replicate, Inc."},
}

ORIGIN = "https://replicate.com"
SCRIPT = re.compile(r"<script\b([^>]*)>([\s\S]*?)</script\s*>", re.IGNORECASE)
PROPS_ID = re.compile(r"""\bid\s*=\s*(["'])react-component-props[^"']*\1""", re.IGNORECASE)
JSON_TYPE = re.compile(r"""\btype\s*=\s*(["'])application/json\1""", re.IGNORECASE)
SIGN_IN_TITLE = re.compile(r"<title>\s*Sign in\s*\|\s*Replicate\s*</title>", re.IGNORECASE)
GITHUB_LOGIN = re.compile(r"""<a\b[^>]*\bhref=["']/login/github/(?:\?[^"']*)?["']""", re.IGNORECASE)
MONEY = re.compile(r"^\d+(?:\.\d+)?$")
MAX_NODES = 4000


def dollars(value: Any) -> float | None:
    if not isinstance(value, str) or not MONEY.match(value.strip()):
        return None
    amount = float(value.strip())
    return amount if math.isfinite(amount) else None


def billing_account(html: str) -> tuple[str, str] | None:
    """The (kind, username) the billing page's React props are about."""
    visited = 0
    for match in SCRIPT.finditer(html):
        if visited >= MAX_NODES:
            break
        attributes, body = match.group(1), match.group(2)
        if not PROPS_ID.search(attributes) or not JSON_TYPE.search(attributes):
            continue
        try:
            payload = json.loads(body)
        except ValueError:
            continue
        queue: list[Any] = [payload]
        index = 0
        while index < len(queue) and visited < MAX_NODES:
            item = queue[index]
            index += 1
            visited += 1
            account = item.get("account") if isinstance(item, dict) else None
            if (
                isinstance(account, dict)
                and account.get("kind") in ("user", "organization")
                and isinstance(account.get("username"), str)
            ):
                username = account["username"].strip()
                if username and username not in (".", "..") and "/" not in username and "\\" not in username:
                    return account["kind"], username
            children = item if isinstance(item, list) else list(item.values()) if isinstance(item, dict) else []
            for child in children:
                if len(queue) >= MAX_NODES:
                    break
                if isinstance(child, (dict, list)):
                    queue.append(child)
    return None


def current_invoice(invoices: list[Any], now: datetime) -> dict[str, Any] | None:
    for invoice in invoices:
        if not isinstance(invoice, dict) or invoice.get("type") != "monthly-usage":
            continue
        ended = invoice.get("ended_before")
        if ended is None:
            return invoice
        if not isinstance(ended, str) or not ended.strip():
            continue
        end = iso(ended)
        if end and datetime.fromisoformat(end) > now:
            return invoice
    return None


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["replicate.com"], required=["sessionid"])
    if not cookie:
        return None

    page = ctx.get(f"{ORIGIN}/account/billing", headers={"Cookie": cookie, "Accept": "text/html"})
    if not page.ok:
        return web_failure(page, "Replicate")
    account = billing_account(page.text)
    if account is None:
        if SIGN_IN_TITLE.search(page.text) and GITHUB_LOGIN.search(page.text):
            return session_expired("Replicate")
        return error("Replicate billing page format changed")
    kind, username = account
    base = f"{ORIGIN}/api/{'organizations' if kind == 'organization' else 'users'}/{quote(username, safe='')}"

    invoices_response = ctx.get(f"{base}/invoices", headers={"Cookie": cookie})
    if not invoices_response.ok:
        return web_failure(invoices_response, "Replicate")
    invoices = invoices_response.data.get("invoices") if isinstance(invoices_response.data, dict) else None
    if not isinstance(invoices, list):
        return error("Replicate billing response format changed: missing invoices")
    invoice = current_invoice(invoices, ctx.now())
    if invoice is None:
        return error("Replicate billing response format changed: no current monthly invoice")
    spent = dollars(invoice.get("total_cost_before_adjustments"))
    if spent is None:
        return error("Replicate billing response format changed: invalid monthly cost")

    credit = None
    credit_response = ctx.get(f"{base}/unused-credit", headers={"Cookie": cookie}, timeout=2)
    if credit_response.ok and isinstance(credit_response.data, dict):
        credit = balance("credit", "Credits", dollars(credit_response.data.get("unused_credit")), "USD")
    return ok(balances=[credit], detail=f"{money(spent)} this month")
