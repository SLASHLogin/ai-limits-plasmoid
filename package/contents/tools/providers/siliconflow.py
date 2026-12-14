# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's siliconflow.js and siliconflow-web.js (https://github.com/steipete/CodexBar, MIT).
"""SiliconFlow: the account balance, in CNY (China) or USD (International).

International accounts answer GET api.siliconflow.com/v1/user/info with an
API key. SiliconFlow retired the China /v1/user/info balance API in August
2026, so China accounts read the console instead: the billing page names the
active subject in an x-subject-id header, and the wallet peek endpoint
returns the balance as an integer string of 10^-12 CNY.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from ._sdk import Context, Response, balance, dig, error, failure, forbidden, num, ok, rate_limited, unauthenticated

SPEC = {
    "id": "siliconflow",
    "name": "SiliconFlow",
    "shortName": "S",
    "symbol": "siliconflow-symbolic.svg",
    "url": "https://cloud.siliconflow.cn/me/expensebill",
    "defaultDetail": "Add a SiliconFlow console cookie (China) or API key (International)",
    "auth": "web",
    "setup": "region \"cn\" (default): cookie in providers.json from a signed-in cloud.siliconflow.cn "
             "request, or browser cookie import. region \"international\": apiKey in providers.json, or "
             "SILICONFLOW_API_KEY. SILICONFLOW_BASE_URL also selects the region",
    "source": "cloud.siliconflow.cn /me/expensebill + walletd-server profile/peek (China); "
              "GET https://api.siliconflow.com/v1/user/info (International)",
    "values": "Account balance (CNY in China, USD International)",
    "icon": {"from": "Lobe Icons siliconcloud.svg", "license": "MIT", "mark": "SiliconFlow logo", "owner": "SiliconFlow"},
}

CN_API = "https://api.siliconflow.cn"
INTL_API = "https://api.siliconflow.com"
CONSOLE = "https://cloud.siliconflow.cn"
BILLING_PAGE = f"{CONSOLE}/me/expensebill"
INTL_CONSOLE = "https://cloud.siliconflow.com"
SESSION_COOKIES = ("__SF_auth.session-token",)
RETIRED_CN = "SiliconFlow retired the China balance API; paste a cloud.siliconflow.cn cookie instead"
SIGN_IN = "SiliconFlow session expired; sign in to cloud.siliconflow.cn again"
MONEY = re.compile(r"^-?(?:\d+|\d+\.\d+)$")


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", default="") or "").strip().lower()
    if raw in ("international", "intl", "global", "com"):
        return "international"
    if raw in ("cn", "china"):
        return "cn"
    origin = str(ctx.setting("baseUrl", ("SILICONFLOW_BASE_URL",), "")).lower()
    return "international" if "api.siliconflow.com" in origin else "cn"


def classify(response: Response) -> dict[str, Any] | None:
    """The record for a console response that is not a plain 200."""
    if response.ok and response.status == 200:
        return None
    if response.status == 401:
        return unauthenticated(SIGN_IN)
    if 300 <= response.status < 400 and "account.siliconflow.cn/login" in (response.header("Location") or ""):
        return unauthenticated(SIGN_IN)
    if response.status == 403:
        return forbidden("SiliconFlow denied access to the console balance; check billing access")
    if response.status == 429:
        return rate_limited()
    return failure(response, "SiliconFlow console request")


def yuan(value: Any) -> float | None:
    """10^-12 CNY integer strings, split as digits rather than divided lossily."""
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,30}", value):
        return None
    return float(Decimal(value).scaleb(-12))


def fetch_console(ctx: Context, cookie: str) -> dict[str, Any]:
    page = ctx.get(BILLING_PAGE, headers={"Cookie": cookie, "Accept": "text/html"})
    problem = classify(page)
    if problem:
        return problem
    subject = page.header("x-subject-id")
    if not subject or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", subject):
        # urllib follows the redirect to the login page, which names no subject.
        return unauthenticated(SIGN_IN)
    wallet = ctx.get(
        f"{CONSOLE}/walletd-server/api/v1/subject/profile/peek",
        headers={"Cookie": cookie, "Referer": BILLING_PAGE, "x-subject-id": subject},
    )
    problem = classify(wallet)
    if problem:
        return problem
    root = wallet.data
    amount = yuan(dig(root, "data", "financialInfo", "balance")) if isinstance(root, dict) and root.get("code") == 20000 else None
    if amount is None:
        return error("SiliconFlow returned an unrecognized wallet response")
    return ok(balances=[balance("balance", "Balance", amount, "CNY")], source_url=BILLING_PAGE)


def fetch_api(ctx: Context, token: str, origin: str) -> dict[str, Any]:
    currency = "CNY" if origin == CN_API else "USD"
    response = ctx.get(f"{origin}/v1/user/info", bearer=token)
    if response.status == 410:
        return error(RETIRED_CN if currency == "CNY" else "SiliconFlow refused the balance query")
    if response.status in (401, 403):
        return unauthenticated("SiliconFlow rejected the API key")
    if not response.ok:
        return failure(response, "SiliconFlow balance request")
    root = response.data
    code = root.get("code") if isinstance(root, dict) else None
    if code == 20092:
        return error(RETIRED_CN if currency == "CNY" else "SiliconFlow refused the balance query")
    if code == 30014:
        return unauthenticated("SiliconFlow rejected the API key")
    data = root.get("data") if isinstance(root, dict) else None
    if code != 20000 or root.get("status") is not True or not isinstance(data, dict):
        return error("SiliconFlow returned an unrecognized response")
    total = data.get("totalBalance")
    if not (isinstance(total, (int, float)) and not isinstance(total, bool)) and not (isinstance(total, str) and MONEY.match(total)):
        return error("SiliconFlow returned an unrecognized response")
    status = data.get("status")
    detail = f"Account {status}" if isinstance(status, str) and status != "normal" and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", status) else None
    console = INTL_CONSOLE if currency == "USD" else CONSOLE
    return ok(balances=[balance("balance", "Balance", num(total, allow_negative=True), currency)], detail=detail, source_url=console)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("SILICONFLOW_API_KEY",))
    if region(ctx) == "international":
        return fetch_api(ctx, token, INTL_API) if token else None
    cookie = ctx.cookie(["cloud.siliconflow.cn", "siliconflow.cn"], required=SESSION_COOKIES)
    if cookie:
        return fetch_console(ctx, cookie)
    # A China key alone only reaches the retired API, which explains itself.
    return fetch_api(ctx, token, CN_API) if token else None
