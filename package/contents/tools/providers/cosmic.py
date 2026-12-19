# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's cosmic.ts (https://github.com/steipete/CodexBar, MIT).
"""Cosmic AI: one project's AI input and output tokens against its plan.

Reads the endpoint behind the official `cosmic billing usage` command with a
Personal Access Token. Input and output are separate allowances, reported as
counts or as strings with k/M suffixes ("300k", "1.5M"). The response has no
reset date, so none is shown.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ._sdk import Context, dig, error, failure, ok, window

SPEC = {
    "id": "cosmic",
    "name": "Cosmic AI",
    "shortName": "C",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.cosmicjs.com",
    "defaultDetail": "Add a Cosmic token and project ID to read usage",
    "auth": "api",
    "setup": "apiKey (Personal Access Token) and projectId in providers.json, or COSMIC_TOKEN and COSMIC_PROJECT_ID",
    "source": "GET https://dapi.cosmicjs.com/v3/projects/usage?project_id=…",
    "values": "Project AI input and output tokens against the plan allowance",
    "icon": None,
}

USAGE_URL = "https://dapi.cosmicjs.com/v3/projects/usage"
ALLOWANCE = re.compile(r"^(\d+(?:\.\d+)?)\s*([km]?)$", re.IGNORECASE)


class _Unrecognized(Exception):
    pass


def _count(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Unrecognized
    if isinstance(value, float) and not math.isfinite(value):
        raise _Unrecognized
    if value < 0 or value != int(value):
        raise _Unrecognized
    return int(value)


def _allowance(value: Any) -> int | None:
    if not isinstance(value, str):
        return _count(value)
    match = ALLOWANCE.match(value.strip())
    if not match:
        return None  # "unlimited" or anything else stays unknown
    scale = {"m": 1_000_000, "k": 1_000}.get(match.group(2).lower(), 1)
    scaled = float(match.group(1)) * scale
    if not math.isfinite(scaled):
        raise _Unrecognized
    return _count(round(scaled))


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("COSMIC_TOKEN",))
    if not token:
        return None
    project = ctx.setting("projectId", ("COSMIC_PROJECT_ID",))
    if not isinstance(project, str) or not project:
        return error("Add the Cosmic projectId in providers.json or COSMIC_PROJECT_ID")

    response = ctx.get(USAGE_URL, params={"project_id": project}, bearer=token,
                       headers={"Origin": "https://app.cosmicjs.com"})
    if not response.ok:
        return failure(response, "Cosmic AI usage request")

    usage = dig(response.data, "usage", "ai")
    allowance = dig(response.data, "plan_info", "ai_tokens")
    usage = usage if isinstance(usage, dict) else {}
    allowance = allowance if isinstance(allowance, dict) else {}
    windows = []
    seen = False
    try:
        for key, label, used_key, limit_key in (
            ("input", "Input", "input_tokens", "max_input"),
            ("output", "Output", "output_tokens", "max_output"),
        ):
            used = _count(usage.get(used_key))
            limit = _allowance(allowance.get(limit_key))
            seen = seen or used is not None or limit is not None
            if used is not None and limit:
                windows.append(window(key, label, used=used, limit=limit))
    except _Unrecognized:
        return error("Cosmic AI returned an unrecognized usage response")
    if not seen:
        return error("Cosmic AI returned an unrecognized usage response")

    detail = None
    if not windows:
        used_in = usage.get("input_tokens")
        used_out = usage.get("output_tokens")
        parts = [f"{value:,} {name}" for value, name in ((used_in, "in"), (used_out, "out")) if isinstance(value, int)]
        if parts:
            detail = "Tokens used: " + ", ".join(parts)
    return ok(windows, detail=detail)
