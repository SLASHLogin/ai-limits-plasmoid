# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's bifrost.ts (https://github.com/steipete/CodexBar, MIT).
"""Bifrost: a virtual key's governance budgets and rate limits.

Bifrost's self-service quota endpoint answers the calling virtual key (sent in
x-bf-vk) with its budgets, plus provider- and model-scoped ones, and its token
and request rate limits. No admin key is involved.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta
from typing import Any

from ._sdk import Context, endpoint_url, error, failure, forbidden, iso, money, num, ok, period_label, window

SPEC = {
    "id": "bifrost",
    "name": "Bifrost",
    "shortName": "B",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://docs.getbifrost.ai/features/governance/virtual-keys",
    "defaultDetail": "Add a Bifrost virtual key and baseUrl to read budgets",
    "auth": "api",
    "setup": "apiKey (virtual key) and baseUrl in providers.json, or BIFROST_API_KEY and BIFROST_BASE_URL",
    "source": "GET {baseUrl}/api/governance/virtual-keys/quota",
    "values": "Virtual-key budgets (USD) and token/request rate limits",
    "icon": None,
}

CALENDAR = re.compile(r"^(\d+(?:\.\d+)?)([dwMQY])$")
GO_PART = re.compile(r"(\d+(?:\.\d*)?|\.\d+)(ns|us|µs|μs|ms|s|m|h)")
SECONDS = {"Y": 31536000, "Q": 7776000, "M": 2592000, "w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1,
           "ms": 1e-3, "us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ns": 1e-9}
CALENDAR_LABELS = {"1M": "Month", "1Q": "Quarter", "1Y": "Year"}


def duration_seconds(raw: str | None) -> float | None:
    if not raw:
        return None
    match = CALENDAR.match(raw)
    if match:
        seconds = float(match.group(1)) * SECONDS[match.group(2)]
    else:
        parts = GO_PART.findall(raw)
        if not parts or "".join(a + b for a, b in parts) != raw:
            return None
        seconds = sum(float(amount) * SECONDS[unit] for amount, unit in parts)
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def timing(ctx: Context, raw: Any, last_reset: Any) -> tuple[float, str | None, str | None]:
    """(sort key, label, next reset) for a Bifrost reset duration.

    Calendar periods (d/w/M/Q/Y) follow the owner's alignment policy, which the
    response omits, so they get no reset time. Sub-day Go durations advance
    from last_reset.
    """
    text = raw.strip() if isinstance(raw, str) else None
    seconds = duration_seconds(text)
    if seconds is None:
        return math.inf, None, None
    label = CALENDAR_LABELS.get(text) or period_label(seconds / 60, text)
    reset = None
    start = iso(last_reset)
    if start and not CALENDAR.match(text):
        began = datetime.fromisoformat(start)
        cycles = max(0, math.floor((ctx.now() - began).total_seconds() / seconds)) + 1
        try:
            reset = (began + timedelta(seconds=cycles * seconds)).isoformat()
        except (OverflowError, ValueError):
            reset = None
    return seconds, label, reset


def scopes(root: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    found = [("", "", root)]
    providers = root.get("provider_configs")
    for index, body in enumerate(providers if isinstance(providers, list) else []):
        if isinstance(body, dict):
            found.append((f"provider-{index}-", str(body.get("provider") or f"Provider {index + 1}"), body))
    models = root.get("model_configs")
    for index, body in enumerate(models if isinstance(models, list) else []):
        if isinstance(body, dict):
            found.append((f"model-{index}-", str(body.get("model_name") or f"Model {index + 1}"), body))
    return found


def effective_limit(budget: dict[str, Any]) -> float | None:
    base = num(budget.get("max_limit"))
    if base is None:
        return None
    amount = num(budget.get("override_amount")) or 0
    mode = budget.get("override_mode")
    cycles = num(budget.get("override_cycles_remaining")) or 0
    active = amount > 0 and (mode == "forever" or (mode == "cycles" and cycles > 0))
    return base + (amount if active else 0)


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("BIFROST_API_KEY",))
    if not token:
        return None
    raw = ctx.setting("baseUrl", ("BIFROST_BASE_URL",))
    if not raw:
        return error("Set baseUrl to your Bifrost gateway in providers.json")
    base = endpoint_url(raw, http="private")
    if base is None:
        return error("Bifrost baseUrl must be HTTPS (HTTP only on a private network)")

    response = ctx.get(f"{base}/api/governance/virtual-keys/quota", headers={"x-bf-vk": token})
    if not response.ok:
        return failure(response, "Bifrost quota request")
    root = response.data
    if not isinstance(root, dict):
        return error("Bifrost answered without a quota object")

    budgets = []
    limits = []
    for scope_id, title, body in scopes(root):
        raw_budgets = body.get("budgets")
        for budget in raw_budgets if isinstance(raw_budgets, list) else []:
            if not isinstance(budget, dict) or not budget.get("id"):
                continue
            seconds, label, reset = timing(ctx, budget.get("reset_duration"), budget.get("last_reset"))
            budgets.append((seconds, scope_id, str(budget["id"]), title, label, reset, effective_limit(budget),
                            num(budget.get("current_usage"))))
        raw_limits = body.get("rate_limits")
        components = [item for item in (raw_limits if isinstance(raw_limits, list) else []) if isinstance(item, dict)]
        # rate_limit is Bifrost's compatibility merge of these components, not another pool.
        if not components and isinstance(body.get("rate_limit"), dict):
            components = [body["rate_limit"]]
        limits.extend((scope_id, title, index, item) for index, item in enumerate(components))
    budgets.sort(key=lambda item: (item[1] != "", item[0], item[2]))

    if root.get("is_active") is False and not budgets and not limits:
        return forbidden("Bifrost virtual key is inactive")

    windows = []
    for _, scope_id, budget_id, title, label, reset, limit, used in budgets:
        name = " ".join(part for part in (title, label or "Budget") if part)
        windows.append(window(f"{scope_id}budget-{budget_id}", name, used=used, limit=limit, reset_at=reset, currency="USD"))
    for scope_id, title, index, item in limits:
        for key, noun in (("token", "Tokens"), ("request", "Requests")):
            limit = num(item.get(f"{key}_max_limit"))
            if limit is None or limit <= 0:
                continue  # a reset-only dimension has no measured usage
            _, label, reset = timing(ctx, item.get(f"{key}_reset_duration"), item.get(f"{key}_last_reset"))
            name = " ".join(part for part in (title, noun, label) if part)
            windows.append(window(f"{scope_id}{key}s-{index}", name,
                                  used=num(item.get(f"{key}_current_usage")), limit=limit, reset_at=reset))

    notes = []
    if root.get("is_active") is False:
        notes.append("Key inactive")
    first = next((item for item in budgets if item[1] == ""), None)
    if first and (first[6] is None or first[6] <= 0) and first[7] is not None and first[7] > 0:
        notes.append(f"{money(first[7])} spent")
    return ok(windows, detail=" · ".join(notes) or None, source_url=base)
