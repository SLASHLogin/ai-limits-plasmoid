# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's zai.js (https://github.com/steipete/CodexBar, MIT).
"""z.ai / GLM Coding Plan: token or credit windows and the MCP allowance.

GET /api/monitor/usage/quota/limit answers the API key on api.z.ai (Global)
or open.bigmodel.cn (BigModel CN). Each limit carries a percentage, a window
length as unit + number, and an epoch-ms reset. BigModel CN also has a
prepaid CNY balance on the www.bigmodel.cn console, read best-effort; an
account without a Coding Plan shows only that balance.

Team usage (BigModel CN) sends the organization and project selectors and
asks for the team scope with type=2.
"""

from __future__ import annotations

from typing import Any

from ._sdk import Context, balance, dig, error, failure, num, ok, period_label, window

SPEC = {
    "id": "zai",
    "name": "z.ai",
    "shortName": "Z",
    "symbol": "zai-symbolic.svg",
    "url": "https://z.ai/manage-apikey/coding-plan/personal/my-plan",
    "defaultDetail": "Add a z.ai / GLM Coding Plan API key to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or Z_AI_API_KEY; region \"global\" (default) or \"bigmodel-cn\". "
             "BigModel CN also reads BIGMODEL_API_KEY / ZHIPU_API_KEY / ZHIPUAI_API_KEY / GLM_API_KEY and "
             "~/.config/bigmodel/api_key. Team: usageScope \"team\" with organizationId and projectId",
    "source": "GET https://api.z.ai/api/monitor/usage/quota/limit (open.bigmodel.cn for BigModel CN), "
              "plus www.bigmodel.cn account report for the CN balance",
    "values": "Coding Plan 5h and weekly token/credit windows, MCP allowance, CN prepaid balance (CNY)",
    "icon": {"from": "Lobe Icons zai.svg", "license": "MIT", "mark": "Z.ai logo", "owner": "Zhipu AI"},
}

REGIONS = {
    "global": ("https://api.z.ai", "https://z.ai/manage-apikey/coding-plan/personal/my-plan",
               "https://z.ai/manage-apikey/coding-plan/personal/my-plan"),
    "bigmodel-cn": ("https://open.bigmodel.cn", "https://bigmodel.cn/coding-plan/personal/usage",
                    "https://bigmodel.cn/coding-plan/team/usage-stats"),
}
ALIASES = {"cn": "bigmodel-cn", "china": "bigmodel-cn", "bigmodel": "bigmodel-cn", "international": "global"}
CN_KEY_ENV = ("BIGMODEL_API_KEY", "ZHIPU_API_KEY", "ZHIPUAI_API_KEY", "GLM_API_KEY")
CN_KEY_FILES = ("~/.coding-relay/glm-api-key", "~/.config/bigmodel/api_key", "~/.config/zhipu/api_key")
BALANCE_URL = "https://www.bigmodel.cn/api/biz/account/query-customer-account-report"
NO_CODING_PLAN = "当前用户不存在coding plan"
# z.ai's limit units: 1 day, 3 hour, 5 minute, 6 week.
UNIT_MINUTES = {1: 1440, 3: 60, 5: 1, 6: 10080}
KNOWN_TYPES = ("TOKENS_LIMIT", "TIME_LIMIT", "CREDIT_LIMIT")


def region(ctx: Context) -> str:
    raw = str(ctx.setting("region", default="") or "").strip().strip("'\"").lower()
    if not raw:
        host = str(ctx.setting("apiHost", ("Z_AI_API_HOST",), "")).lower()
        raw = "bigmodel-cn" if "bigmodel.cn" in host else "global"
    raw = ALIASES.get(raw, raw)
    return raw if raw in REGIONS else "global"


def api_key(ctx: Context, where: str) -> str | None:
    if where == "bigmodel-cn":
        return ctx.secret("apiKey", env=("Z_AI_API_KEY",) + CN_KEY_ENV, files=CN_KEY_FILES)
    return ctx.secret("apiKey", env=("Z_AI_API_KEY",))


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_limit(raw: Any) -> dict[str, Any] | None:
    """One recognised limit, or None for unknown or malformed entries."""
    if not isinstance(raw, dict) or raw.get("type") not in KNOWN_TYPES:
        return None
    if not (is_int(raw.get("unit")) and is_int(raw.get("number")) and is_int(raw.get("percentage"))):
        return None
    ints = {key: raw.get(key) if is_int(raw.get(key)) else None for key in ("usage", "currentValue", "remaining")}
    usage, current, remaining = ints["usage"], ints["currentValue"], ints["remaining"]
    percent = float(raw["percentage"])
    # Counts, when present, are more precise than the rounded percentage.
    if usage is not None and usage > 0:
        used = None
        if remaining is not None:
            used = max(usage - remaining, usage - remaining if current is None else current)
        elif current is not None:
            used = current
        if used is not None:
            percent = max(0, min(usage, used)) / usage * 100.0
    minutes = None
    if raw["number"] > 0 and raw["unit"] in UNIT_MINUTES:
        minutes = raw["number"] * UNIT_MINUTES[raw["unit"]]
    if raw["type"] == "TIME_LIMIT" and raw["unit"] == 5 and raw["number"] == 1:
        minutes = 30 * 1440  # the monthly MCP marker
    reset = raw.get("nextResetTime") if is_int(raw.get("nextResetTime")) else None
    return {"type": raw["type"], "percent": max(0.0, min(100.0, percent)), "minutes": minutes, "reset": reset}


def limit_window(ctx: Context, id: str, limit: dict[str, Any], label: str) -> dict[str, Any] | None:
    reset = limit["reset"]
    # A five-hour reset cannot be further away than five hours; never guess a timezone fix.
    if reset is not None and limit["type"] != "TIME_LIMIT" and limit["minutes"] == 300:
        if reset > ctx.now().timestamp() * 1000 + (5 * 3600 + 60) * 1000:
            reset = None
    return window(id, label, used_percent=limit["percent"], reset_at=reset)


def cn_balance(ctx: Context, token: str) -> dict[str, Any] | None:
    response = ctx.get(BALANCE_URL, bearer=token, timeout=5)
    body = response.data if response.ok else None
    if not isinstance(body, dict) or body.get("success") is not True:
        return None
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    value = num(data.get("availableBalance"), allow_negative=True)
    if value is None:
        value = num(data.get("balance"), allow_negative=True)
    return balance("balance", "Balance", value, "CNY")


def fetch(ctx: Context) -> dict[str, Any] | None:
    where = region(ctx)
    token = api_key(ctx, where)
    if not token:
        return None
    base, dashboard, team_dashboard = REGIONS[where]

    team = str(ctx.setting("usageScope", default="personal")).lower() == "team"
    headers: dict[str, str] = {}
    params = None
    if team:
        organization = str(ctx.setting("organizationId", ("Z_AI_BIGMODEL_ORGANIZATION",)) or "").strip()
        project = str(ctx.setting("projectId", ("Z_AI_BIGMODEL_PROJECT",)) or ctx.setting("workspaceId") or "").strip()
        if not organization or not project:
            return error("z.ai team usage needs organizationId and projectId")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in organization + project):
            return error("z.ai team headers contain invalid characters")
        headers = {"Bigmodel-Organization": organization, "Bigmodel-Project": project}
        params = {"type": 2}
        dashboard = team_dashboard

    response = ctx.get(f"{base}/api/monitor/usage/quota/limit", bearer=token, headers=headers, params=params)
    if not response.ok:
        return failure(response, "z.ai quota request")
    root = response.data
    if not isinstance(root, dict):
        return error("z.ai answered the quota request without JSON")

    no_plan = (where == "bigmodel-cn" and not team and root.get("success") is False
               and root.get("code") == 500 and root.get("msg") == NO_CODING_PLAN)
    if no_plan:
        prepaid = cn_balance(ctx, token)
        if prepaid is None:
            return error("No GLM Coding Plan on this account")
        return ok(balances=[prepaid], detail="No Coding Plan", source_url=dashboard)
    if root.get("success") is not True or root.get("code") != 200:
        message = root.get("msg") if isinstance(root.get("msg"), str) else "invalid response"
        return error(f"z.ai quota API error: {message[:80]}")
    limits_raw = dig(root, "data", "limits")
    if not isinstance(limits_raw, list):
        return error("Unsupported z.ai quota format; check the Usage Dashboard")

    limits = [item for item in map(parse_limit, limits_raw) if item]
    plan_limits = sorted(
        (item for item in limits if item["type"] in ("TOKENS_LIMIT", "CREDIT_LIMIT")),
        key=lambda item: item["minutes"] if item["minutes"] is not None else float("inf"),
    )
    mcp = next((item for item in reversed(limits) if item["type"] == "TIME_LIMIT"), None)

    windows = []
    if plan_limits:
        # CodexBar shows the shortest window and the longest one.
        first = plan_limits[0]
        windows.append(limit_window(ctx, "session", first, period_label(first["minutes"], "Quota")))
        if len(plan_limits) >= 2:
            last = plan_limits[-1]
            windows.append(limit_window(ctx, "long", last, period_label(last["minutes"], "Quota")))
    if mcp:
        windows.append(limit_window(ctx, "mcp", mcp, "MCP"))

    data = root.get("data") or {}
    plan = next((value.strip() for value in (data.get(key) for key in ("planName", "plan", "plan_type", "packageName", "level"))
                 if isinstance(value, str) and value.strip()), None)
    detail = plan
    if len(limits) < len(limits_raw):
        detail = f"{plan} · more quota on the dashboard" if plan else "More quota on the dashboard"

    balances = [cn_balance(ctx, token)] if where == "bigmodel-cn" and not team else []
    return ok(windows, balances=balances, detail=detail, source_url=dashboard)
