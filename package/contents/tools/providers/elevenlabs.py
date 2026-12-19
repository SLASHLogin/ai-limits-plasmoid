# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's elevenlabs.js (https://github.com/steipete/CodexBar, MIT).
"""ElevenLabs: the subscription's character credits and voice slots.

GET /v1/user/subscription with the key in the xi-api-key header. The key
needs the user_read permission; ElevenLabs says which problem it has in
detail.code (or the legacy detail.status) of a 401/403 answer.
"""

from __future__ import annotations

from typing import Any

from ._sdk import (
    Context,
    dig,
    endpoint_setting,
    error,
    failure,
    forbidden,
    ok,
    split_query,
    title_case,
    unauthenticated,
    window,
)

SPEC = {
    "id": "elevenlabs",
    "name": "ElevenLabs",
    "shortName": "E",
    "symbol": "elevenlabs-symbolic.svg",
    "url": "https://elevenlabs.io/app/subscription",
    "defaultDetail": "Add an ElevenLabs API key to read credits",
    "auth": "api",
    "setup": "apiKey in providers.json, or ELEVENLABS_API_KEY / XI_API_KEY (needs user_read); "
    "optional baseUrl or ELEVENLABS_API_URL (HTTPS)",
    "source": "GET https://api.elevenlabs.io/v1/user/subscription",
    "values": "Character credits this period, voice slots, professional voice slots",
    "icon": {"from": "Lobe Icons elevenlabs.svg", "license": "MIT", "mark": "ElevenLabs logo", "owner": "ElevenLabs"},
}

DEFAULT_BASE = "https://api.elevenlabs.io"


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def refused(response: Any) -> dict[str, Any]:
    detail = dig(response.data, "detail")
    codes = [dig(detail, "code"), dig(detail, "status")] if isinstance(detail, dict) else []
    if all(code is None or isinstance(code, str) for code in codes):
        for code in codes:
            code = code.strip().lower() if code else ""
            if code == "invalid_api_key":
                return unauthenticated("ElevenLabs rejected the API key; update it in providers.json")
            if code in ("missing_permissions", "insufficient_permissions"):
                return forbidden("ElevenLabs API key lacks the user_read permission")
    if response.status == 401:
        return unauthenticated("ElevenLabs could not authenticate the API key")
    return forbidden("ElevenLabs denied access for the API key; check its permissions and IP allowlist")


def fetch(ctx: Context) -> dict[str, Any] | None:
    token = ctx.secret("apiKey", env=("ELEVENLABS_API_KEY", "XI_API_KEY"))
    if not token:
        return None
    base = endpoint_setting(ctx, "baseUrl", ("ELEVENLABS_API_URL",), DEFAULT_BASE, bare_host=True, query=True)
    if base is None:
        return error("ElevenLabs baseUrl must use HTTPS")
    path, rest = split_query(base)
    url = path + ("/user/subscription" if path.endswith("/v1") else "/v1/user/subscription") + rest

    response = ctx.get(url, headers={"xi-api-key": token})
    if response.status in (401, 403):
        return refused(response)
    if not response.ok:
        return failure(response, "ElevenLabs subscription request")
    data = response.data
    if not isinstance(data, dict) or not all(is_int(data.get(key)) for key in ("character_count", "character_limit")):
        return error("ElevenLabs answered with an unrecognised subscription")
    for key in ("voice_slots_used", "voice_limit", "professional_voice_slots_used", "professional_voice_limit",
                "next_character_count_reset_unix"):
        if data.get(key) is not None and not is_int(data.get(key)):
            return error("ElevenLabs answered with an unrecognised subscription")

    windows = [
        window("credits", "Credits", used=data["character_count"], limit=data["character_limit"],
               reset_at=data.get("next_character_count_reset_unix")),
        window("voice-slots", "Voices", used=data.get("voice_slots_used"), limit=data.get("voice_limit")),
        window("professional-voices", "Pro voices", used=data.get("professional_voice_slots_used"),
               limit=data.get("professional_voice_limit")),
    ]
    tier = data.get("tier").strip() if isinstance(data.get("tier"), str) else ""
    status = data.get("status").strip() if isinstance(data.get("status"), str) else ""
    detail = title_case(tier) if tier else status
    if tier and status and status.lower() != "active":
        detail += f" · {status}"
    return ok(windows, detail=detail or None)
