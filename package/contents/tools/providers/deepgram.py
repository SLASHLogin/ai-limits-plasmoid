# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's deepgram.js (https://github.com/steipete/CodexBar, MIT).
"""Deepgram: summarized usage of one project, or of every project the key sees.

Deepgram's usage breakdown reports requests, audio hours, tokens, and TTS
characters, but no allowance or balance, so the totals are a detail line.
"""

from __future__ import annotations

import math
from typing import Any
from urllib.parse import quote

from ._sdk import Context, Response, dig, endpoint_setting, error, failure, forbidden, num, ok, unauthenticated

SPEC = {
    "id": "deepgram",
    "name": "Deepgram",
    "shortName": "D",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://console.deepgram.com/project/",
    "defaultDetail": "Add a Deepgram API key to read usage",
    "auth": "api",
    "setup": "apiKey in providers.json, or DEEPGRAM_API_KEY (needs usage:read); optional projectId "
             "(DEEPGRAM_PROJECT_ID) and apiUrl (DEEPGRAM_API_URL, HTTPS)",
    "source": "GET https://api.deepgram.com/v1/projects and /v1/projects/<id>/usage/breakdown",
    "values": "Requests and audio hours across the reported usage period",
    "icon": None,
}

DEFAULT_BASE = "https://api.deepgram.com/v1"
FIELDS = ("hours", "total_hours", "agent_hours", "tokens_in", "tokens_out", "tts_characters", "requests")


class Stop(Exception):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__()
        self.record = record


def get_json(ctx: Context, url: str, key: str) -> Any:
    response: Response = ctx.get(url, headers={"Authorization": f"Token {key}"})
    if response.status == 401 and not response.error:
        raise Stop(unauthenticated("Deepgram API key is invalid or expired"))
    if response.status == 403 and not response.error:
        raise Stop(forbidden("The Deepgram key lacks usage:read for this project"))
    if not response.ok:
        raise Stop(failure(response, "Deepgram usage request"))
    if response.data is None:
        raise Stop(error("Deepgram answered without JSON"))
    return response.data


def fmt(value: float) -> str:
    if not math.isfinite(value):
        return "0"
    return f"{value:,.0f}" if value == int(value) else f"{value:,.1f}"


def _valid_project_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned in (".", "..") or "/" in cleaned or "\\" in cleaned:
        return None
    return cleaned


def fetch(ctx: Context) -> dict[str, Any] | None:
    key = ctx.secret("apiKey", env=("DEEPGRAM_API_KEY",))
    if not key:
        return None
    base = endpoint_setting(ctx, "apiUrl", ("DEEPGRAM_API_URL",), DEFAULT_BASE, bare_host=True)
    if base is None:
        return error("The Deepgram apiUrl must use HTTPS")
    project = ctx.setting("projectId", ("DEEPGRAM_PROJECT_ID",))
    try:
        if project is not None:
            valid = _valid_project_id(project)
            if valid is None:
                return error("Invalid Deepgram projectId")
            projects = [valid]
        else:
            listed = dig(get_json(ctx, f"{base}/projects", key), "projects")
            if not isinstance(listed, list):
                return error("Deepgram answered without a project list")
            projects = [pid for pid in (_valid_project_id(dig(item, "project_id")) for item in listed) if pid]
        if not projects:
            return error("No Deepgram projects are visible to this API key")
        totals = dict.fromkeys(FIELDS, 0.0)
        for project_id in projects:
            payload = get_json(ctx, f"{base}/projects/{quote(project_id, safe='')}/usage/breakdown", key)
            results = dig(payload, "results")
            if not isinstance(results, list):
                return error("Deepgram answered without usage results")
            for row in results:
                for field in FIELDS:
                    try:
                        totals[field] += float(num(dig(row, field)) or 0)
                    except OverflowError:
                        return error("Deepgram returned non-finite usage totals")
    except Stop as stop:
        return stop.record

    if not all(math.isfinite(value) for value in totals.values()):
        return error("Deepgram returned non-finite usage totals")
    parts = [f"{fmt(totals['requests'])} requests"]
    if totals["hours"]:
        parts.append(f"{fmt(totals['hours'])} h audio")
    tokens = totals["tokens_in"] + totals["tokens_out"]
    if tokens and math.isfinite(tokens):
        parts.append(f"{fmt(tokens)} tokens")
    if totals["tts_characters"]:
        parts.append(f"{fmt(totals['tts_characters'])} TTS chars")
    return ok(detail=" · ".join(parts))
