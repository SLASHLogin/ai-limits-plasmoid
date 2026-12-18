# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's atlascloud.js (https://github.com/steipete/CodexBar, MIT).
"""Atlas Cloud: the account-wide available USD balance.

GET /public/v1/balance with the key as a bearer token. The key needs
account balance read permission (the owner's key, or an Account Admin or
Finance key for a team). Coding Plan quotas are a separate meter, not read.
"""

from __future__ import annotations

import re
from typing import Any

from ._sdk import Context, balance, dig, error, failure, ok

SPEC = {
    "id": "atlascloud",
    "name": "Atlas Cloud",
    "shortName": "A",
    "symbol": "atlascloud-symbolic.svg",
    "url": "https://www.atlascloud.ai/console",
    "defaultDetail": "Add an Atlas Cloud API key to read the balance",
    "auth": "api",
    "setup": "apiKey in providers.json, or ATLASCLOUD_API_KEY",
    "source": "GET https://api.atlascloud.ai/public/v1/balance",
    "values": "Account balance (USD)",
    "icon": {"from": "Lobe Icons atlascloud.svg", "license": "MIT", "mark": "Atlas Cloud logo", "owner": "Atlas Cloud"},
}

URL = "https://api.atlascloud.ai/public/v1/balance"
DECIMAL = re.compile(r"^-?\d+(?:\.\d+)?$")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("ATLASCLOUD_API_KEY",))
    if not token:
        return None
    response = ctx.get(URL, bearer=token)
    if not response.ok:
        return failure(response, "Atlas Cloud balance request")
    data = response.data
    value = dig(data, "available", "value")
    if (
        dig(data, "object") != "balance"
        or dig(data, "scope") != "account"
        or dig(data, "available", "currency") != "usd"
        or not isinstance(value, str)
        or not DECIMAL.match(value)
    ):
        return error("Atlas Cloud answered with an unrecognised USD balance")
    return ok(balances=[balance("balance", "Balance", value, "USD")])
