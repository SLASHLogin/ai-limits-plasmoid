# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's workbuddy.js (https://github.com/steipete/CodexBar, MIT).
"""WorkBuddy: the credit allowance shown on www.workbuddy.cn's Plans & usage.

The website billing API answers a signed-in www.workbuddy.cn session. It
binds the session to the browser's User-Agent, so the request sends the
pasted User-Agent, or Chrome's reduced Linux User-Agent for the installed
Chrome major version (and the previous major, for an update that has not
been relaunched yet).

The summary sums the credit packages; the paid (then free) package listings
supply the cycle end, a China Standard Time stamp, as the reset. Reward
("benefit") credits are broken out as their own window; they lapse grant by
grant, so their earliest expiry is a detail rather than a reset.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ._sdk import Context, error, failure, forbidden, ok, rate_limited, unauthenticated, window

SPEC = {
    "id": "workbuddy",
    "name": "WorkBuddy",
    "shortName": "W",
    "symbol": "workbuddy-symbolic.svg",
    "url": "https://www.workbuddy.cn/profile/plans-usage",
    "defaultDetail": "Paste a www.workbuddy.cn session cookie to read credits",
    "auth": "web",
    "setup": "cookie in providers.json (Cookie header from www.workbuddy.cn/profile/plans-usage) and, "
             "for a non-Chrome session, userAgent from the same request; or browser cookie import",
    "source": "POST https://www.workbuddy.cn/billing/meter/get-user-resource-summary, "
              "plus the paid/free package listings for the cycle end",
    "values": "Credits left of the cycle allowance with reset, reward credits, plan name",
    "icon": {"from": "Lobe Icons workbuddy.svg", "license": "MIT", "mark": "WorkBuddy logo", "owner": "Tencent"},
}

ORIGIN = "https://www.workbuddy.cn"
CST = timezone(timedelta(hours=8))
EXPIRED = "WorkBuddy session expired; sign in at www.workbuddy.cn or paste a fresh Cookie header"
CHROME_PROGRAMS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
# Package codes the WorkBuddy 5.6.2 client sends; the listings reject requests without them.
PAID_CODES = [
    "TCACA_code_002_AkiJS3ZHF5", "TCACA_code_005_maRGyrHhw1", "TCACA_code_003_FAnt7lcmRT",
    "TCACA_code_023_4xbGhMrE6q", "TCACA_code_026_BaESVICNoi", "TCACA_code_027_0FCGVA6vSa",
    "TCACA_code_009_0XmEQc2xOf", "TCACA_code_038_OhvqZtiPKr", "TCACA_code_036_lupO5WgNdG",
]
FREE_CODES = [
    "TCACA_code_001_PqouKr6QWV", "TCACA_code_008_cfWoLwvjU4", "TCACA_code_035_ArVxJcGDsm",
    "TCACA_code_006_DbXS0lrypC", "TCACA_code_039_KRcQj7wUat", "TCACA_code_040_mi9rCYg46x",
    "TCACA_code_007_nzdH5h4Nl0", "TCACA_code_028_NtpWi0jzXs", "TCACA_code_037_WxOD3MpI2o",
    "TCACA_code_029_6wCGEWquYy", "TCACA_code_030_BjSt89qTvr",
]
BENEFIT_CODE = "TCACA_code_007_nzdH5h4Nl0"


class Failed(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(record.get("detail"))
        self.record = record


def amount(value: Any) -> float | None:
    """Billing amounts are decimal strings ("500"); numbers are accepted too."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value >= 0 and value == value and value != float("inf") else None
    if isinstance(value, str) and re.fullmatch(r"\d+(?:\.\d+)?", value.strip()):
        return float(value.strip())
    return None


def cycle_end(value: Any) -> datetime | None:
    """A zone-less China Standard Time stamp; the dashboard resets one second after it."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
        return (parsed + timedelta(seconds=1)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def chrome_major(ctx: Context) -> int | None:
    configured = ctx.setting("chromeMajorVersion")
    if configured is not None:
        try:
            return int(configured)
        except (TypeError, ValueError):
            return None
    for program in CHROME_PROGRAMS:
        if not ctx.which(program):
            continue
        result = ctx.run([program, "--version"], timeout=5)
        match = re.search(r"(\d+)\.\d+", result.stdout) if result and result.returncode == 0 else None
        if match:
            return int(match.group(1))
    return None


def user_agents(ctx: Context) -> list[str | None]:
    manual = ctx.setting("userAgent", ("WORKBUDDY_USER_AGENT",))
    if isinstance(manual, str) and manual:
        return [manual]
    major = chrome_major(ctx)
    if major is None or major <= 1:
        return [None]
    agent = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{}.0.0.0 Safari/537.36"
    return [agent.format(major), agent.format(major - 1)]


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["workbuddy.cn", "www.workbuddy.cn"])
    if not cookie:
        return None
    agents = user_agents(ctx)
    if agents[0] is not None and re.search(r"[^\x20-\x7e]", agents[0]):
        return error("Paste the WorkBuddy User-Agent as a single header value")

    def post(agent: str | None, path: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Cookie": cookie, "Origin": ORIGIN, "Referer": f"{ORIGIN}/profile/plans-usage"}
        if agent:
            headers["User-Agent"] = agent
        response = ctx.post(f"{ORIGIN}{path}", headers=headers, json_body=body, timeout=15)
        if response.status == 401:
            raise Failed(unauthenticated(EXPIRED))
        if response.status == 403:
            raise Failed(forbidden("WorkBuddy denied access to billing data"))
        if response.status == 429:
            raise Failed(rate_limited())
        if not response.ok or response.status != 200:
            raise Failed(failure(response, "WorkBuddy billing request"))
        root = response.data
        if not isinstance(root, dict):
            raise Failed(error("Invalid WorkBuddy billing response"))
        if root.get("code") != 0:
            raise Failed(error(f"WorkBuddy billing API returned code {root.get('code')}"))
        if not isinstance(root.get("data"), dict):
            raise Failed(error("Invalid WorkBuddy billing response: data"))
        return root["data"]

    summary, agent, last = None, None, None
    for candidate in agents:
        try:
            summary, agent = post(candidate, "/billing/meter/get-user-resource-summary", {}), candidate
            break
        except Failed as failed:
            if failed.record["state"] != "unauthenticated":
                return failed.record
            last = failed.record
    if summary is None:
        return last

    packages = summary.get("Packages")
    if not isinstance(packages, list):
        return error("Invalid WorkBuddy billing response: Packages")
    total = remaining = frozen = 0.0
    for item in packages:
        if not isinstance(item, dict):
            return error("Invalid WorkBuddy billing response: package")
        if item.get("CapacityUnit") != "credits":
            continue
        item_total, item_remaining = amount(item.get("CycleTotalCapacity")), amount(item.get("CycleRemainCapacity"))
        if item_total is None or item_remaining is None:
            return error("Invalid WorkBuddy billing response: capacity")
        total += item_total
        remaining += item_remaining
        if "CycleFrozenCapacity" in item:
            item_frozen = amount(item.get("CycleFrozenCapacity"))
            if item_frozen is None:
                return error("Invalid WorkBuddy billing response: CycleFrozenCapacity")
            frozen += item_frozen

    reward_total = reward_remaining = 0.0
    for group in summary.get("CreditGroups") if isinstance(summary.get("CreditGroups"), list) else []:
        if not isinstance(group, dict) or group.get("Kind") != "benefit" or group.get("CapacityUnit") != "credits":
            continue
        group_total, group_remaining = amount(group.get("CycleTotalCapacity")), amount(group.get("CycleRemainCapacity"))
        if group_total is not None and group_remaining is not None:
            reward_total += group_total
            reward_remaining += group_remaining
    wants_rewards = reward_total > 0

    # The reset is optional: a failed listing keeps the balance.
    now = ctx.now()
    paid_reset = free_reset = reward_expiry = None
    for path, codes, is_free in (
        ("/billing/meter/get-user-resource-paid-packages", PAID_CODES, False),
        ("/billing/meter/get-user-resource-free-packages", FREE_CODES, True),
    ):
        try:
            page = post(agent, path, {"PageNumber": 1, "PageSize": 100, "PackageCodes": codes, "Status": [0, 3]})
        except Failed:
            page = {}
        for account in page.get("Accounts") if isinstance(page.get("Accounts"), list) else []:
            if not isinstance(account, dict) or account.get("CapacityUnit") != "credits":
                continue
            end = cycle_end(account.get("CycleEndTime"))
            if end is None or end <= now:
                continue
            if not is_free:
                paid_reset = end if paid_reset is None or end < paid_reset else paid_reset
            elif account.get("PackageCode") == BENEFIT_CODE:
                left = amount(account.get("CycleCapacityRemain"))
                if left and (reward_expiry is None or end < reward_expiry):
                    reward_expiry = end
            elif free_reset is None or end < free_reset:
                free_reset = end
        # Paid cycles refill the allowance; the free listing only helps without one, or for rewards.
        if not is_free and paid_reset and not wants_rewards:
            break
    reset = paid_reset or free_reset

    windows = []
    if total > 0:
        windows.append(window("credits", "Credits", remaining=min(remaining, total), limit=total, reset_at=reset.isoformat() if reset else None))
    if wants_rewards:
        windows.append(window("rewards", "Rewards", remaining=min(reward_remaining, reward_total), limit=reward_total))

    parts = []
    plan = summary.get("SubscriptionPackageName")
    if isinstance(plan, str) and plan.strip():
        parts.append(plan.strip())
    if total <= 0:
        parts.append(f"{remaining:g} credits left")
    if frozen > 0:
        parts.append(f"{frozen:g} reserved")
    if wants_rewards and reward_expiry:
        last_day = (reward_expiry - timedelta(seconds=1)).astimezone(CST)
        parts.append(f"rewards lapse {last_day.day} {last_day.strftime('%b')}")
    return ok(windows, detail=" · ".join(parts) or None)
