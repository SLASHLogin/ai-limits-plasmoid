# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's Ollama provider and ollama-api.ts (https://github.com/steipete/CodexBar, MIT).
"""Ollama Cloud: included monthly credits, legacy session/weekly meters, and
purchased credits.

Two sources, tried in CodexBar's automatic order: an ollama.com session cookie
reads the signed-in settings page, and an API key reads /api/balance. When the
cookie read fails and a key is set, the key is tried next.
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import (
    Context,
    balance,
    error,
    failure,
    money,
    num,
    ok,
    period_label,
    unauthenticated,
    window,
)

SPEC = {
    "id": "ollama",
    "name": "Ollama",
    "shortName": "O",
    "symbol": "ollama-symbolic.svg",
    "url": "https://ollama.com/settings",
    "defaultDetail": "Add an Ollama API key or session cookie to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or OLLAMA_API_KEY; or an ollama.com cookie (pasted or browser import)",
    "source": "GET https://ollama.com/api/balance (API key), or the https://ollama.com/settings page (cookie)",
    "values": "Monthly included credits (or legacy 5h/7d meters) and purchased credit balance",
    "icon": {"from": "Lobe Icons ollama.svg", "license": "MIT", "mark": "Ollama logo", "owner": "Ollama Inc."},
}

BALANCE_URL = "https://ollama.com/api/balance"
SETTINGS_URL = "https://ollama.com/settings"
COOKIE_DOMAINS = ["ollama.com", "www.ollama.com"]
SESSION_COOKIES = [
    "session",
    "__Secure-session",
    "ollama_session",
    "__Host-ollama_session",
    "wos-session",
    "__Secure-next-auth.session-token",
    "next-auth.session-token",
    # next-auth splits long tokens into chunks.
    "__Secure-next-auth.session-token.0",
    "next-auth.session-token.0",
]


# --- API key: /api/balance ----------------------------------------------------


def parse_balance(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return error("Ollama returned an unrecognized credit balance response")
    windows: list[dict[str, Any] | None] = []
    balances: list[dict[str, Any] | None] = []
    detail = None

    purchased = data.get("purchased")
    if isinstance(purchased, dict):
        balances.append(balance("credits", "Credits", purchased.get("balance_usd"), "USD"))

    included = data.get("included")
    if isinstance(included, dict):
        session, weekly = included.get("session"), included.get("weekly")
        if session is not None or weekly is not None:
            # Legacy shape: remaining percentages per rolling window.
            for entry, minutes, key in ((session, 300, "session"), (weekly, 10080, "weekly")):
                if isinstance(entry, dict):
                    windows.append(window(
                        key, period_label(minutes),
                        remaining_percent=num(entry.get("remaining_percent")),
                        reset_at=entry.get("resets_at")))
        else:
            allowance = num(included.get("allowance_usd"))
            left = num(included.get("balance_usd"), allow_negative=True)
            if allowance is not None and left is not None:
                used = max(0.0, allowance - left)
                detail = f"{money(used)} used this month"
                period = included.get("period")
                reset = period.get("until") if isinstance(period, dict) else None
                windows.append(window("month", "Month", used=used, limit=allowance, reset_at=reset, currency="USD"))
    return ok(windows, balances=balances, detail=detail)


def fetch_api(ctx: Context, key: str) -> dict[str, Any]:
    response = ctx.get(BALANCE_URL, bearer=key)
    if response.status in (401, 403):
        return unauthenticated("Ollama API key is invalid or expired")
    if not response.ok:
        return failure(response, "Ollama balance request")
    return parse_balance(response.data)


# --- cookie: the settings page ---------------------------------------------------

MONTHLY_LABELS = ("Monthly usage", "Free usage")
SESSION_LABELS = ("Session usage", "Hourly usage")
USAGE_LABELS = MONTHLY_LABELS + SESSION_LABELS + ("Weekly usage",)
AMOUNT = r"((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)"
WALLET_AMOUNT = r"\$" + AMOUNT


def _money(text: str | None) -> float | None:
    value = num(text.replace(",", "")) if text else None
    return float(value) if value is not None else None


def parse_plan(html: str) -> str | None:
    patterns = (
        r"Included usage\s*</span>\s*<span[^>]*>([^<]+)</span",
        r"Cloud Usage\s*</span>\s*<span[^>]*>([^<]+)</span>",
        r"<h[1-6][^>]*>\s*Usage credits\s*<span[^>]*>\s*([^<]+)</span",
    )
    for pattern in patterns:
        match = re.search(pattern, html, re.S)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return None


def parse_wallet(html: str) -> dict[str, float]:
    """Credit balance and monthly credits used from the "Usage credits" section."""
    page = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>", "", html).replace("&nbsp;", " ")
    heading = r"<h[1-6][^>]*>\s*Usage credits(?:\s*<span[^>]*>[^<]*</span\s*>)?\s*</h[1-6]\s*>"
    section = re.search(heading + r"(.*?)(?=</section\s*>|<h[1-6]\b|$)", page, re.I | re.S)
    if not section:
        return {}
    wallet = section.group(1)
    fields = {
        "balance": r"^\s*(?:<div[^>]*>\s*)*<span[^>]*>\s*" + WALLET_AMOUNT + r"\s*</span\s*>",
        "used": r"<span[^>]*>\s*Monthly credits used\s*</span\s*>\s*<span[^>]*>\s*" + WALLET_AMOUNT + r"\s*</span\s*>",
    }
    found: dict[str, float] = {}
    for name, pattern in fields.items():
        match = re.search(pattern, wallet, re.I)
        value = _money(match.group(1)) if match else None
        if value is not None:
            found[name] = value
    return found


def _block(labels: tuple[str, ...], html: str) -> tuple[float, str | None, str] | None:
    for label in labels:
        match = re.search(r">\s*" + re.escape(label) + r"\s*<", html)
        if not match:
            continue
        tail = html[match.end():]
        bounds = [m.start() for other in USAGE_LABELS if other != label
                  for m in [re.search(r">\s*" + re.escape(other) + r"\s*<", tail)] if m]
        text = tail[:min(bounds) if bounds else len(tail)][:4000]
        percent = _percent(text)
        if percent is None:
            continue
        reset = re.search(r'data-time="([^"]+)"', text)
        return percent, reset.group(1) if reset else None, label
    return None


def _percent(text: str) -> float | None:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%\s*used", text, re.I)
    if match:
        return float(match.group(1))
    match = re.search(r"\$" + AMOUNT + r"\s+of\s+\$" + AMOUNT + r"\s+used", text, re.I)
    if match:
        used, limit = _money(match.group(1)), _money(match.group(2))
        if used is not None and limit:
            return used / limit * 100
    match = re.search(r"width:\s*([0-9]+(?:\.[0-9]+)?)%", text, re.I)
    return float(match.group(1)) if match else None


def looks_signed_out(html: str) -> bool:
    lower = html.lower()
    if "<form" not in lower:
        return False

    def attr(name: str, value: str) -> bool:
        return f'{name}="{value}"' in lower or f"{name}='{value}'" in lower

    if "/auth/signin" in lower or any(attr(n, v) for n in ("action", "href") for v in ("/login", "/signin")):
        return True
    email = attr("type", "email") or attr("name", "email")
    password = attr("type", "password") or attr("name", "password")
    heading = "sign in to ollama" in lower or "log in to ollama" in lower
    return (email and password) or (heading and (email or password))


def parse_settings(html: str) -> dict[str, Any]:
    wallet = parse_wallet(html)
    monthly = _block(MONTHLY_LABELS, html)
    session = _block(SESSION_LABELS, html)
    weekly = _block(("Weekly usage",), html)
    if not (monthly or session or weekly or wallet):
        if looks_signed_out(html):
            return unauthenticated("Ollama session expired; sign in at ollama.com again")
        return error("Could not parse Ollama usage")

    windows: list[dict[str, Any] | None] = []
    primary = monthly or session
    if primary:
        percent, reset, label = primary
        if label in MONTHLY_LABELS:
            name = "Month"
        elif label == "Session usage":
            name = period_label(300)
        else:
            name = "Hour"
        windows.append(window(name.lower(), name, used_percent=percent, reset_at=reset))
    if weekly:
        windows.append(window("weekly", period_label(10080), used_percent=weekly[0], reset_at=weekly[1]))

    parts = [part for part in (parse_plan(html),) if part]
    if "used" in wallet:
        parts.append(f"{money(wallet['used'])} used this month")
    credits = balance("credits", "Credits", wallet["balance"], "USD") if "balance" in wallet else None
    return ok(windows, balances=[credits], detail=" · ".join(parts) or None)


def fetch_web(ctx: Context, cookie: str) -> dict[str, Any]:
    response = ctx.get(SETTINGS_URL, headers={"Cookie": cookie, "Accept": "text/html"})
    if response.status in (401, 403):
        return unauthenticated("Ollama session expired; sign in at ollama.com again")
    if not response.ok:
        return failure(response, "Ollama settings request")
    return parse_settings(response.text)


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("OLLAMA_API_KEY",))
    cookie = ctx.cookie(COOKIE_DOMAINS, required=SESSION_COOKIES)
    if cookie:
        record = fetch_web(ctx, cookie)
        if record["state"] == "ok" or not key:
            return record
    if key:
        return fetch_api(ctx, key)
    return None
