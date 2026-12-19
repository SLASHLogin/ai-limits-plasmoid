# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's GoogleAIUltraProviderDescriptor.swift (https://github.com/steipete/CodexBar, MIT).
"""Google AI Ultra: the monthly coding-agent allowance, as Hermes Agent reports it.

Google's pilot gives personal Ultra subscribers one monthly allowance shared
across participating coding agents. Hermes Agent's Google plugin owns the
sign-in, token renewal and the quota request; this module only runs

    hermes usage --provider google-ai-ultra --json

and reads the "Monthly allowance" window from its report. It never reads
Hermes's credentials or contacts Google itself.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from ._sdk import Context, error, iso, num, ok, unauthenticated, window

SPEC = {
    "id": "googleaiultra",
    "name": "Google AI Ultra",
    "shortName": "U",
    "symbol": "googleaiultra-symbolic.svg",
    "url": "https://aistudio.google.com/docs/google-ai-plan-in-other-apps",
    "defaultDetail": "Sign in to Google AI Ultra in Hermes Agent to read usage",
    "auth": "cli",
    "setup": "Hermes Agent with its Google plugin, signed in to Google AI Ultra "
             "(hermes on PATH, cliPath in providers.json, or HERMES_CLI_PATH)",
    "source": "hermes usage --provider google-ai-ultra --json",
    "values": "Monthly coding-agent allowance used, with its reset",
    "icon": {"from": "Lobe Icons google.svg", "license": "MIT", "mark": "Google logo", "owner": "Google LLC"},
}

ARGUMENTS = ("usage", "--provider", "google-ai-ultra", "--json")
TIMEOUT_SECONDS = 60
SIGN_IN_MARKERS = (
    "not logged in",
    "not signed in",
    "unauthenticated",
    "authentication required",
    "login required",
    "please log in",
    "please sign in",
    "no credential is configured",
)
# Hermes says this when it has never been given a Google login: the provider
# is not set up here, so the row is left out rather than shown as signed out.
NOT_SET_UP = "no credential is configured"
SIGN_IN = "Sign in to Google AI Ultra in Hermes Agent, then refresh"
UNAVAILABLE = "Hermes usage unavailable; check the Google AI Ultra sign-in and update the Hermes Google plugin"
INVALID = "Invalid Hermes usage report"


def hermes_binary(ctx: Context) -> str | None:
    override = ctx.setting("cliPath", ("HERMES_CLI_PATH",))
    if isinstance(override, str) and override:
        return str(ctx.path(override))
    if ctx.which("hermes"):
        return "hermes"
    local = ctx.path("~/.local/bin/hermes")
    return str(local) if local.is_file() else None


def requires_sign_in(message: str) -> bool:
    text = message.lower()
    return any(marker in text for marker in SIGN_IN_MARKERS)


def parse(text: str, ctx: Context) -> dict[str, Any] | None:
    try:
        report = json.loads(text)
    except (ValueError, TypeError):
        return error(INVALID)
    if not isinstance(report, dict):
        return error(INVALID)
    reason = report.get("error") or report.get("unavailable_reason")
    if reason:
        reason = str(reason)
        if NOT_SET_UP in reason.lower():
            return None
        return unauthenticated(SIGN_IN) if requires_sign_in(reason) else error(UNAVAILABLE)

    fetched = iso(report.get("fetched_at"))
    windows = report.get("windows")
    monthly = [item for item in windows if isinstance(item, dict) and item.get("label") == "Monthly allowance"] \
        if isinstance(windows, list) else []
    if report.get("provider") != "google-ai-ultra" or report.get("source") != "google" or fetched is None \
            or len(monthly) != 1:
        return error(INVALID)
    now = ctx.now()
    if datetime.fromisoformat(fetched) > now:
        return error(INVALID)
    used = monthly[0].get("used_percent")
    if isinstance(used, bool) or not isinstance(used, (int, float)) or num(used) is None or not 0 <= used <= 100:
        return error(INVALID)

    reset = None
    raw_reset = monthly[0].get("resets_at")
    if raw_reset is not None:
        reset = iso(raw_reset) if isinstance(raw_reset, str) else None
        if reset is None:
            return error(INVALID)
        if datetime.fromisoformat(reset) <= now:
            # A reset already in the past means the report is stale.
            return error(UNAVAILABLE)
    return ok([window("month", "Month", used_percent=used, reset_at=reset)])


def fetch(ctx: Context) -> dict[str, Any] | None:
    binary = hermes_binary(ctx)
    if not binary:
        return None
    result = ctx.run([binary, *ARGUMENTS], timeout=TIMEOUT_SECONDS)
    if result is None:
        return error("Hermes usage could not be started or timed out")
    if result.returncode != 0:
        message = result.stderr or ""
        if NOT_SET_UP in message.lower():
            return None
        return unauthenticated(SIGN_IN) if requires_sign_in(message) else error(UNAVAILABLE)
    return parse(result.stdout, ctx)
