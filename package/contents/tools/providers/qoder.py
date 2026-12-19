# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's qoder.js (https://github.com/steipete/CodexBar, MIT).
"""Qoder: big-model credits from the account dashboard, qoder.com or qoder.com.cn.

/api/v2/me/usages/big_model_credits gives the member's quota (merged with a
shared quota when present). A Teams member with an empty personal quota
draws on the organization: /sash/api/v2/me/usage carries its resource
package, or, for enterprise display mode, the member's shared quota comes
from /api/v1/me/organization-shared-usages and the reset from /userplan.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from ._web import cookie_header, curl_headers, curl_url, epoch, is_curl, pasted
from ._sdk import BROWSER_UA, Context, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "qoder",
    "name": "Qoder",
    "shortName": "Q",
    "symbol": "qoder-symbolic.svg",
    "url": "https://qoder.com/account/usage",
    "defaultDetail": "Sign in to qoder.com to read credits",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header, or a cURL capture whose URL picks qoder.com.cn), "
             "region: \"cn\" for qoder.com.cn, or browser cookies",
    "source": "GET https://qoder.com/api/v2/me/usages/big_model_credits (or qoder.com.cn), "
              "plus /sash/api/v2/me/usage for Teams",
    "values": "Big-model credits; Teams organization balance",
    "icon": {"from": "Lobe Icons qoder.svg", "license": "MIT", "mark": "Qoder logo", "owner": "Alibaba Group"},
}

GLOBAL = "qoder.com"
CHINA = "qoder.com.cn"


class Invalid(Exception):
    pass


def field(data: dict[str, Any], camel: str, snake: str) -> Any:
    value = data.get(camel)
    return data.get(snake) if value is None else value


def quota(summary: Any) -> tuple[float, float, float]:
    if not isinstance(summary, dict):
        raise Invalid("missing quota summary")
    used = num(field(summary, "usedValue", "used_value"))
    total = num(field(summary, "limitValue", "limit_value"))
    if used is None or total is None:
        raise Invalid("invalid quota number")
    remaining_raw = field(summary, "remainingValue", "remaining_value")
    remaining = max(0, total - used) if remaining_raw is None else num(remaining_raw)
    if remaining is None:
        raise Invalid("invalid quota number")
    return used, total, remaining


def member_window(root: Any) -> tuple[dict[str, Any] | None, float, Any]:
    """The member's merged quota window, its total, and its reset."""
    if not isinstance(root, dict):
        raise Invalid("invalid response")
    container = field(root, "totalQuota", "total_quota")
    if not isinstance(container, dict):
        raise Invalid("missing total quota")
    used, total, remaining = quota(field(container, "quotaSummary", "quota_summary"))
    shared = field(root, "sharedQuota", "shared_quota")
    if isinstance(shared, dict) and field(shared, "quotaSummary", "quota_summary") is not None:
        extra = quota(field(shared, "quotaSummary", "quota_summary"))
        used, total, remaining = used + extra[0], total + extra[1], remaining + extra[2]
    if total == 0 and (used or remaining):
        raise Invalid("zero total quota with usage")
    reset = epoch(field(root, "nextResetAt", "next_reset_at"))
    credits = window("credits", "Credits", remaining=min(total, remaining), limit=total, reset_at=reset) if total > 0 else None
    return credits, total, reset


def org_window(total: Any, used: Any, remaining: Any, exceeded: bool, reset: Any) -> dict[str, Any] | None:
    total = num(total)
    if total is None or total <= 0:
        return None
    remaining = num(remaining)
    if remaining is not None:
        return window("org", "Org", remaining=min(total, remaining), limit=total, reset_at=reset)
    if exceeded:
        return window("org", "Org", used=total, limit=total, reset_at=reset)
    return window("org", "Org", used=num(used), limit=total, reset_at=reset)


def organization(ctx: Context, origin: str, headers: dict[str, str], member_reset: Any) -> dict[str, Any] | None:
    def optional(path: str) -> Any:
        response = ctx.get(origin + path, headers=headers, timeout=3)
        return response.data if response.ok else None

    presentation = optional("/sash/api/v2/me/usage")
    if not isinstance(presentation, dict):
        return None
    if presentation.get("displayMode") == "qoder":
        usage = presentation.get("qoderUsage")
        if not isinstance(usage, dict) or usage.get("userType") != "teams":
            return None
        if usage.get("usageType") not in (None, "credits"):
            return None
        package = usage.get("orgResourcePackage")
        if not isinstance(package, dict) or package.get("available") is False:
            return None
        if num(package.get("used")) is None:
            return None
        refresh = epoch(usage.get("refreshAt")) or epoch(usage.get("expiresAt")) or member_reset
        return org_window(package.get("cap"), package.get("used"), package.get("remaining"),
                          usage.get("isQuotaExceeded") is True, refresh)
    if presentation.get("displayMode") != "enterprise":
        return None
    shared = optional("/api/v1/me/organization-shared-usages/big_model_credits")
    shared_quota = shared.get("shared_quota") if isinstance(shared, dict) else None
    summary = shared_quota.get("quota_summary") if isinstance(shared_quota, dict) else None
    if summary is None:
        return None
    used, total, remaining = quota(summary)
    if total <= 0 or remaining > total:
        return None
    plan = optional("/api/v1/me/userplan")
    refresh = None
    if isinstance(plan, dict):
        for key in ("next_refresh_date", "end_date"):
            value = plan.get(key)
            if value is not None and not (isinstance(value, (int, float)) and value <= 0):
                refresh = epoch(value)
                break
    return org_window(total, used, remaining, False, refresh or member_reset)


def candidates(ctx: Context) -> list[tuple[str, str]]:
    """(site, Cookie header) pairs to try, a pasted header bound to one site."""
    if ctx.cookie_source() == "off":
        return []
    region = str(ctx.config.get("region", "")).strip().lower()
    raw = pasted(ctx)
    if raw:
        site = CHINA if region in ("cn", "china", CHINA) else GLOBAL
        if is_curl(raw):
            try:
                parsed_host = urlparse(curl_url(raw) or "").hostname
            except ValueError:
                parsed_host = None
            host = (parsed_host or curl_headers(raw).get("host", "")).lower()
            if host == CHINA or host.endswith("." + CHINA):
                site = CHINA
        header = cookie_header(ctx, [site])
        return [(site, header)] if header else []
    sites = [CHINA] if region in ("cn", "china", CHINA) else [GLOBAL] if region else [GLOBAL, CHINA]
    found = []
    for site in sites:
        header = ctx.cookie([site])
        if header:
            found.append((site, header))
    return found


def fetch(ctx: Context) -> dict[str, Any] | None:
    sessions = candidates(ctx)
    if not sessions:
        return None
    rejected = False
    for site, cookie in sessions:
        origin = f"https://{site}"
        headers = {
            "Cookie": cookie,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": BROWSER_UA,
            "Origin": origin,
            "Referer": f"{origin}/account/usage",
            "X-Requested-With": "XMLHttpRequest",
            "Bx-V": "2.5.35",
        }
        response = ctx.get(f"{origin}/api/v2/me/usages/big_model_credits", headers=headers)
        if response.status in (401, 403):
            rejected = True
            continue
        if not response.ok:
            return failure(response, "Qoder usage request")
        detail = "China" if site == CHINA else None
        try:
            credits, total, reset = member_window(response.data)
            if total > 0:
                return ok([credits], detail=detail)
            org = organization(ctx, origin, headers, reset)
        except Invalid as problem:
            return error(f"Could not parse Qoder usage: {problem}")
        if org is None:
            return ok([], detail="No Qoder credits on this plan")
        return ok([org], detail="Teams")
    if rejected:
        return unauthenticated("Qoder session expired; sign in again or paste a fresh cookie")
    return None
