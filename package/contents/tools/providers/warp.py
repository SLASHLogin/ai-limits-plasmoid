# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's WarpUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Warp: monthly AI credits and add-on (bonus) credits.

One GraphQL query, GetRequestLimitInfo, answered for a Warp API key (wk-...).
The API still names credits "requests". Add-on credits are summed across the
user's own grants and every workspace's grants, as Warp's billing page does.
"""

from __future__ import annotations

import platform
from typing import Any

from ._sdk import Context, dig, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "warp",
    "name": "Warp",
    "shortName": "W",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.warp.dev/settings/billing",
    "defaultDetail": "Add a Warp API key to read credit usage",
    "auth": "api",
    "setup": "apiKey in providers.json (Warp → Settings → Platform → API Keys), or WARP_API_KEY / WARP_TOKEN",
    "source": "POST https://app.warp.dev/graphql/v2?op=GetRequestLimitInfo",
    "values": "Monthly credits used of the plan limit, and add-on credits remaining",
    "icon": None,
}

URL = "https://app.warp.dev/graphql/v2?op=GetRequestLimitInfo"
QUERY = """query GetRequestLimitInfo($requestContext: RequestContext!) {
  user(requestContext: $requestContext) {
    __typename
    ... on UserOutput {
      user {
        requestLimitInfo {
          isUnlimited
          nextRefreshTime
          requestLimit
          requestsUsedSinceLastRefresh
        }
        bonusGrants {
          requestCreditsGranted
          requestCreditsRemaining
          expiration
        }
        workspaces {
          bonusGrantsInfo {
            grants {
              requestCreditsGranted
              requestCreditsRemaining
              expiration
            }
          }
        }
      }
    }
  }
}"""


def _true(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return isinstance(value, str) and value.strip().lower() in {"true", "1", "yes"}


def addon(user: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """The add-on credit pool as a window, or a short note when no grant total is known."""
    grants = [g for g in (user.get("bonusGrants") or []) if isinstance(g, dict)]
    for workspace in user.get("workspaces") or []:
        grants += [g for g in (dig(workspace, "bonusGrantsInfo", "grants") or []) if isinstance(g, dict)]
    measured = []
    unmeasured_remaining = 0
    for grant in grants:
        rem = num(grant.get("requestCreditsRemaining"))
        tot = num(grant.get("requestCreditsGranted"))
        if rem is None:
            continue
        rem_int = max(0, int(rem))
        if tot is not None and tot > 0:
            measured.append((rem_int, int(tot)))
        else:
            unmeasured_remaining += rem_int
    remaining = sum(r for r, _ in measured)
    total = sum(t for _, t in measured)
    if total > 0:
        return window("addon", "Add-on", remaining=min(remaining, total), limit=total), None
    if unmeasured_remaining > 0:
        return None, f"{unmeasured_remaining} add-on credits"
    return None, None


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("WARP_API_KEY", "WARP_TOKEN"))
    if not token:
        return None
    os_context = {"category": "Linux", "name": "Linux", "version": platform.release() or "unknown"}
    response = ctx.post(
        URL,
        bearer=token,
        headers={
            # Warp's edge limiter answers 429 unless the agent looks like Warp's own client.
            "User-Agent": "Warp/1.0",
            "x-warp-client-id": "warp-app",
            "x-warp-os-category": os_context["category"],
            "x-warp-os-name": os_context["name"],
            "x-warp-os-version": os_context["version"],
        },
        json_body={
            "query": QUERY,
            "variables": {"requestContext": {"clientContext": {}, "osContext": os_context}},
            "operationName": "GetRequestLimitInfo",
        },
    )
    if not response.ok:
        return failure(response, "Warp usage request")
    data = response.data
    if not isinstance(data, dict):
        return error("Warp returned an unreadable response")
    errors = data.get("errors")
    if isinstance(errors, list) and errors:
        message = " ".join(str(dig(errors, 0, "message") or "").split())[:120]
        if "unauth" in message.lower():
            return unauthenticated("Warp rejected the API key; update it in providers.json")
        return error(f"Warp API error: {message}" if message else "Warp API error")
    user = dig(data, "data", "user", "user")
    info = dig(user, "requestLimitInfo")
    if not isinstance(info, dict):
        return error("Warp answered without credit limit info")

    pool, note = addon(user)
    if _true(info.get("isUnlimited")):
        # Unlimited plans have no quota to divide; only add-on credits are counted.
        return ok([pool], detail=" · ".join(filter(None, ("Unlimited credits", note))))
    used = num(info.get("requestsUsedSinceLastRefresh"))
    monthly = window("credits", "Credits", used=int(used) if used is not None else None,
                     limit=num(info.get("requestLimit")), reset_at=info.get("nextRefreshTime"))
    return ok([monthly, pool], detail=note)
