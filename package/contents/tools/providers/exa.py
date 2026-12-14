# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's exa.js (https://github.com/steipete/CodexBar, MIT).
"""Exa: one API key's month-to-date spend, through the Team Management API.

Needs a team service key (Team Management access is enabled by Exa support)
and the ID of the API key to watch. Exa reports spend only: no balance,
allowance, or reset, so the spend is a detail line.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from ._b4a import month_start, usd
from ._sdk import Context, error, failure, forbidden, iso, num, ok, unauthenticated

SPEC = {
    "id": "exa",
    "name": "Exa",
    "shortName": "E",
    "symbol": "exa-symbolic.svg",
    "url": "https://dashboard.exa.ai/api-keys",
    "defaultDetail": "Add an Exa service key and API key ID",
    "auth": "api",
    "setup": "apiKey (a Team Management service key) and apiKeyId (the watched key's ID) in providers.json, "
             "or EXA_SERVICE_KEY and EXA_API_KEY_ID",
    "source": "GET https://admin-api.exa.ai/team-management/api-keys/<id>/usage",
    "values": "Month-to-date spend of the selected API key (USD)",
    "icon": {"from": "Lobe Icons exa.svg", "license": "MIT", "mark": "Exa logo", "owner": "Exa Labs, Inc."},
}

BASE = "https://admin-api.exa.ai/team-management/api-keys"


def js_iso(moment: datetime) -> str:
    """The timestamp as JavaScript's toISOString writes it, which Exa echoes back."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def same_moment(value: Any, moment: datetime) -> bool:
    stamp = iso(value) if isinstance(value, str) else None
    return stamp is not None and datetime.fromisoformat(stamp) == moment


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("EXA_SERVICE_KEY",))
    if not key:
        return None
    key_id = str(ctx.setting("apiKeyId", ("EXA_API_KEY_ID",), "")).strip()
    if not key_id or key_id in (".", ".."):
        return error("Set apiKeyId to the ID of the Exa API key to watch (not the service key)")
    end = ctx.now().replace(microsecond=0)
    start = month_start(end)

    response = ctx.get(
        f"{BASE}/{quote(key_id, safe='')}/usage",
        headers={"x-api-key": key},
        params={"start_date": js_iso(start), "end_date": js_iso(end)},
    )
    if response.status == 401 and not response.error:
        return unauthenticated("Exa rejected the service key; ordinary search API keys are not supported")
    if response.status == 403 and not response.error:
        return forbidden("Exa Team Management must be enabled, and both keys must belong to the same team")
    if not response.ok:
        return failure(response, "Exa usage request")
    data = response.data if isinstance(response.data, dict) else {}
    cost = data.get("total_cost_usd")
    period = data.get("period") if isinstance(data.get("period"), dict) else {}
    if (isinstance(cost, bool) or not isinstance(cost, (int, float)) or num(cost) is None
            or not same_moment(period.get("start"), start) or not same_moment(period.get("end"), end)):
        return error("Exa returned an unrecognized API key usage response")
    return ok(detail=f"{usd(cost)} this month")
