# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's WindsurfWebFetcher.swift and WindsurfStatusProbe.swift (https://github.com/steipete/CodexBar, MIT).
"""Windsurf: the plan's daily and weekly quotas.

Two sources, as in CodexBar's auto mode:

1. GetPlanStatus on windsurf.com (ConnectRPC over protobuf), authorized by
   the devin_* session bundle from the website's localStorage. CodexBar
   imports that bundle from Chromium on macOS; here it is pasted, as in
   CodexBar's manual mode.
2. The plan cache Windsurf keeps in its own state.vscdb
   (windsurf.settings.cachedPlanInfo). It only updates while Windsurf runs.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ._sdk import Context, error, failure, num, ok, period_label, unauthenticated, window

SPEC = {
    "id": "windsurf",
    "name": "Windsurf",
    "shortName": "W",
    "symbol": "windsurf-symbolic.svg",
    "url": "https://windsurf.com/subscription/usage",
    "defaultDetail": "Launch Windsurf, or add a windsurf.com session bundle, to read usage",
    "auth": "local",
    "setup": "Windsurf's own cache (~/.config/Windsurf/User/globalStorage/state.vscdb), or session in "
             "providers.json: the JSON bundle of devin_session_token, devin_auth1_token, devin_account_id, "
             "devin_primary_org_id from windsurf.com's localStorage",
    "source": "POST https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/GetPlanStatus, "
              "or windsurf.settings.cachedPlanInfo in state.vscdb",
    "values": "Daily and weekly quota (percent used); cached message and flow-action counts on older plans; plan",
    "icon": {"from": "Lobe Icons windsurf.svg", "license": "MIT", "mark": "Windsurf logo", "owner": "Cognition AI, Inc."},
}

PLAN_STATUS_URL = "https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/GetPlanStatus"
SESSION_KEYS = {
    "session": ("devin_session_token", "devinSessionToken", "sessionToken"),
    "auth1": ("devin_auth1_token", "devinAuth1Token", "auth1Token"),
    "account": ("devin_account_id", "devinAccountId", "accountID", "accountId"),
    "org": ("devin_primary_org_id", "devinPrimaryOrgId", "primaryOrgID", "primaryOrgId"),
}


# --- the session bundle ------------------------------------------------------


def session_bundle(raw: Any) -> dict[str, str] | None:
    """The four devin_* values, from a JSON object or "key=value" lines."""
    values: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        try:
            values = json.loads(text)
        except ValueError:
            values = {}
            for segment in text.strip("{}").replace(";", "\n").replace(",", "\n").splitlines():
                cut = min((i for i in (segment.find("="), segment.find(":")) if i >= 0), default=-1)
                if cut > 0:
                    values[segment[:cut].strip().strip("\"'")] = segment[cut + 1:].strip().strip("\"'")
    if not isinstance(values, dict):
        return None
    bundle = {}
    for name, keys in SESSION_KEYS.items():
        found = next((str(values[key]).strip() for key in keys
                      if isinstance(values.get(key), str) and values[key].strip()), None)
        if not found:
            return None
        bundle[name] = found
    return bundle


# --- protobuf ------------------------------------------------------------------


def varint(data: bytes, index: int) -> tuple[int, int]:
    result = shift = 0
    while index < len(data):
        byte = data[index]
        index += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, index
        shift += 7
        if shift >= 64:
            break
    raise ValueError("truncated protobuf")


def fields(data: bytes):
    """(field number, wire type, value) for each field of one message."""
    index = 0
    while index < len(data):
        key, index = varint(data, index)
        number, wire = key >> 3, key & 7
        if number == 0:
            raise ValueError("malformed protobuf key")
        if wire == 0:
            value, index = varint(data, index)
        elif wire == 1:
            value, index = data[index:index + 8], index + 8
        elif wire == 2:
            length, index = varint(data, index)
            if index + length > len(data):
                raise ValueError("truncated protobuf")
            value, index = data[index:index + length], index + length
        elif wire == 5:
            value, index = data[index:index + 4], index + 4
        else:
            raise ValueError("unsupported protobuf wire type")
        if index > len(data):
            raise ValueError("truncated protobuf")
        yield number, wire, value


def encode_request(token: str) -> bytes:
    raw = token.encode("utf-8")
    length = bytearray()
    size = len(raw)
    while size >= 0x80:
        length.append((size & 0x7F) | 0x80)
        size >>= 7
    length.append(size)
    # 1: auth_token, 2: include_top_up_status = true
    return b"\x0a" + bytes(length) + raw + b"\x10\x01"


def decode_plan_status(data: bytes) -> dict[str, Any]:
    status: dict[str, Any] = {}
    for number, wire, value in fields(data):
        if number == 1 and wire == 2:
            for inner, inner_wire, inner_value in fields(value):
                if inner == 1 and inner_wire == 2:
                    for info, info_wire, info_value in fields(inner_value):
                        if info == 2 and info_wire == 2:
                            status["plan"] = info_value.decode("utf-8", errors="replace")
                elif (inner, inner_wire) in ((14, 0), (15, 0), (17, 0), (18, 0)):
                    status[inner] = inner_value
    return status


# --- records -------------------------------------------------------------------


def quota_window(id: str, minutes: int, remaining: Any, reset_unix: Any) -> dict[str, Any] | None:
    reset = reset_unix if (num(reset_unix) or 0) > 0 else None
    # Protobuf omits a zero remaining percentage; a reset says the window exists.
    if remaining is None and reset is None:
        return None
    return window(id, period_label(minutes), remaining_percent=remaining or 0, reset_at=reset)


def from_web(ctx: Context, bundle: dict[str, str]) -> dict[str, Any]:
    response = ctx.post(PLAN_STATUS_URL, data=encode_request(bundle["session"]), timeout=15, headers={
        "Content-Type": "application/proto",
        "Accept": "application/proto",
        "Connect-Protocol-Version": "1",
        "Origin": "https://windsurf.com",
        "Referer": "https://windsurf.com/profile",
        "x-auth-token": bundle["session"],
        "x-devin-session-token": bundle["session"],
        "x-devin-auth1-token": bundle["auth1"],
        "x-devin-account-id": bundle["account"],
        "x-devin-primary-org-id": bundle["org"],
    })
    if response.status in (400, 401, 403):
        return unauthenticated("Windsurf session expired; paste a fresh session bundle")
    if not response.ok:
        return failure(response, "Windsurf plan request")
    try:
        status = decode_plan_status(response.body)
    except (ValueError, IndexError):
        return error("Could not parse the Windsurf plan status")
    return ok([quota_window("daily", 1440, status.get(14), status.get(17)),
               quota_window("weekly", 10080, status.get(15), status.get(18))], detail=status.get("plan"))


def cached_plan(ctx: Context) -> dict[str, Any] | None:
    path = ctx.config_home / "Windsurf" / "User" / "globalStorage" / "state.vscdb"
    if not path.is_file():
        return None
    try:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25)
        try:
            row = connection.execute(
                "SELECT value FROM ItemTable WHERE key = 'windsurf.settings.cachedPlanInfo' LIMIT 1").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return {}
    if not row or row[0] is None:
        return {}
    value = row[0]
    candidates = [value] if isinstance(value, str) else []
    if isinstance(value, bytes):
        candidates = [value.decode(encoding, errors="ignore") for encoding in ("utf-8", "utf-16-le")]
    for text in candidates:
        try:
            parsed = json.loads(text.strip("\x00 \t\r\n"))
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def count_window(id: str, label: str, used: Any, remaining: Any, total: Any) -> dict[str, Any] | None:
    total_value = num(total)
    if not total_value:
        return None
    used_value = num(used)
    if used_value is None and num(remaining) is not None:
        used_value = total_value - num(remaining)
    if used_value is None:
        return None
    return window(id, label, used=max(0, min(total_value, used_value)), limit=total_value)


def from_cache(plan: dict[str, Any]) -> dict[str, Any]:
    quota = plan.get("quotaUsage") if isinstance(plan.get("quotaUsage"), dict) else {}
    usage = plan.get("usage") if isinstance(plan.get("usage"), dict) else {}

    def percent_window(id: str, minutes: int, remaining_key: str, reset_key: str) -> dict[str, Any] | None:
        remaining = num(quota.get(remaining_key), allow_negative=True)
        if remaining is None:
            return None
        return window(id, period_label(minutes), remaining_percent=remaining, reset_at=quota.get(reset_key))

    first = percent_window("daily", 1440, "dailyRemainingPercent", "dailyResetAtUnix") or count_window(
        "messages", "Messages", usage.get("usedMessages"), usage.get("remainingMessages"), usage.get("messages"))
    second = percent_window("weekly", 10080, "weeklyRemainingPercent", "weeklyResetAtUnix") or count_window(
        "flows", "Flow actions", usage.get("usedFlowActions"), usage.get("remainingFlowActions"),
        usage.get("flowActions"))
    plan_name = plan.get("planName") if isinstance(plan.get("planName"), str) else None
    record = ok([first, second], detail=plan_name)
    if not record["windows"]:
        record["detail"] = "Windsurf's cached plan has no usage; open Windsurf to refresh it"
    return record


def fetch(ctx: Context) -> dict[str, Any] | None:
    raw = ctx.setting("session")
    if raw:
        bundle = session_bundle(raw)
        if bundle is None:
            return error("The Windsurf session needs devin_session_token, devin_auth1_token, "
                         "devin_account_id, and devin_primary_org_id")
        record = from_web(ctx, bundle)
        if record["state"] == "ok":
            return record
        cached = cached_plan(ctx)
        return from_cache(cached) if cached else record
    cached = cached_plan(ctx)
    if cached is None:
        return None
    if not cached:
        return error("Could not read Windsurf's cached plan; sign in to Windsurf first")
    return from_cache(cached)
