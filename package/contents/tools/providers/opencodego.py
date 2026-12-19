# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's OpenCodeGoUsageFetcher.swift, OpenCodeGoProviderDescriptor.swift and
# OpenCodeGoLocalUsageReader.swift (https://github.com/steipete/CodexBar, MIT).
"""OpenCode Go: the subscription's five-hour, weekly and monthly quotas.

Sources, in CodexBar's Auto order:
  1. an API key (apiKey / OPENCODE_API_KEY) against GET /zen/go/v1/usage;
  2. an opencode.ai browser session against the Console (/console/api/go/status,
     plus the prepaid Zen balance from /console/api/billing/status), with the
     legacy /workspace/<id>/go page as fallback;
  3. the OpenCode CLI's own login (opencode.db `credential` table, or the
     `opencode-go` entry of the older auth.json), used against the usage API.
The CLI login is read-only and is never used when an API key is configured or
the request is scoped by a pasted cookie or a workspace id.

CodexBar's device-local estimate (local request costs divided by fixed
$12/$30/$60 denominators) is not ported: it is not a quota the account reports.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from ._opencode import database_path
from ._sdk import Context, balance, error, failure, ok, unauthenticated
from .opencode import (
    BASE,
    CONSOLE_BILLING,
    CONSOLE_GO_STATUS,
    COOKIE_DOMAINS,
    SESSION_COOKIES,
    OpenCodeError,
    console_balance,
    console_get,
    is_null_status,
    legacy_billing_text,
    legacy_percent,
    legacy_reset,
    normalize_workspace,
    page_text,
    parse_console_go,
    parse_meter,
    parse_subscription_json,
    payload_number,
    has_customer,
    quota_windows,
    request_cookie,
    resolve_workspace,
    with_legacy_fallback,
    USD_SCALE,
)

SPEC = {
    "id": "opencodego",
    "name": "OpenCode Go",
    "shortName": "O",
    "symbol": "opencodego-symbolic.svg",
    "url": "https://opencode.ai/auth",
    "defaultDetail": "Add an OpenCode API key, sign in with the OpenCode CLI, or add an opencode.ai cookie",
    "auth": "api",
    "setup": "apiKey in providers.json, or OPENCODE_API_KEY; else the OpenCode CLI login "
             "(~/.local/share/opencode/opencode.db or auth.json); else cookie (opencode.ai) in providers.json "
             "or browser cookies, optional workspaceId or CODEXBAR_OPENCODEGO_WORKSPACE_ID",
    "source": "GET https://opencode.ai/zen/go/v1/usage, or the Console's /console/api/go/status with a session cookie",
    "values": "5h, weekly and monthly quota; Zen prepaid balance with a browser session",
    "icon": {"from": "Lobe Icons opencode.svg", "license": "MIT", "mark": "OpenCode logo", "owner": "Anomaly Innovations, Inc."},
}

USAGE_API = f"{BASE}/zen/go/v1/usage"
NO_SUBSCRIPTION = "No OpenCode Go subscription or supported prepaid balance is available"


# --- the usage API ---------------------------------------------------------------


def parse_api_usage(data: Any, ctx: Context) -> list[dict[str, Any] | None] | None:
    """usage.rolling/weekly/monthly with `percent` already in 0..100 (0.5 means 0.5%)."""
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    rolling = parse_meter(usage.get("rolling"), ctx, fraction_or_percent=False)
    if rolling is None:
        return None
    weekly = None
    if usage.get("weekly") is not None:
        weekly = parse_meter(usage.get("weekly"), ctx, fraction_or_percent=False)
        if weekly is None:
            return None
    monthly = parse_meter(usage.get("monthly"), ctx, fraction_or_percent=False)
    return quota_windows(rolling, weekly, monthly)


def api_usage(ctx: Context, token: str) -> dict[str, Any]:
    """A record from the usage API: ok with windows, or the failure."""
    response = ctx.get(USAGE_API, bearer=token)
    if not response.ok:
        if response.status in (401, 403) and not response.error:
            return unauthenticated("OpenCode Go rejected the API key or CLI login")
        return failure(response, "OpenCode Go usage request")
    windows = parse_api_usage(response.data, ctx)
    if windows is None:
        return error("OpenCode Go answered without usage fields")
    return ok(windows)


# --- the CLI login -----------------------------------------------------------------


class CredentialError(Exception):
    pass


def credential_token(value: Any) -> str:
    if not isinstance(value, str) or not value or re.search(r"[\s\x00-\x1f\x7f]", value):
        raise CredentialError
    return value


def cli_credential(ctx: Context) -> str | None:
    """The active OpenCode CLI credential, read-only. None when there is no login.

    v2 keeps credentials in opencode.db's `credential` table; an existing table
    wins over a stale legacy auth.json. An `opencode-go` row beats the general
    `opencode` one; two active rows for the same integration are ambiguous.
    """
    directory = ctx.data_home / "opencode"
    database = database_path(ctx)
    if database is None:
        return None
    try:
        exists = database.exists()
    except (OSError, ValueError):
        raise CredentialError from None
    if not exists:
        return legacy_credential(ctx, directory / "auth.json")
    try:
        connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
    except (sqlite3.Error, OSError, ValueError):
        raise CredentialError from None
    try:
        tables = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'credential'").fetchall()
        if not tables:
            return legacy_credential(ctx, directory / "auth.json")
        rows = connection.execute(
            "SELECT integration_id, value FROM credential "
            "WHERE active = 1 AND integration_id IN ('opencode-go', 'opencode') "
            "ORDER BY CASE integration_id WHEN 'opencode-go' THEN 0 ELSE 1 END LIMIT 2").fetchall()
    except sqlite3.Error:
        raise CredentialError from None
    finally:
        connection.close()
    if not rows:
        return None
    integration, value = rows[0]
    if len(rows) > 1 and rows[1][0] == integration:
        raise CredentialError
    try:
        credential = json.loads(value) if isinstance(value, str) else None
    except ValueError:
        credential = None
    if not isinstance(credential, dict):
        raise CredentialError
    if credential.get("type") == "key":
        return credential_token(credential.get("key"))
    if credential.get("type") == "oauth":
        expires = credential.get("expires")
        if isinstance(expires, bool) or not isinstance(expires, (int, float)) or expires != int(expires) \
                or expires / 1000 <= ctx.now().timestamp():
            raise CredentialError
        return credential_token(credential.get("access"))
    raise CredentialError


def legacy_credential(ctx: Context, path: Path) -> str | None:
    if not path.exists():
        return None
    entries = ctx.read_json(path)
    if not isinstance(entries, dict):
        raise CredentialError
    entry = entries.get("opencode-go")
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise CredentialError
    if entry.get("type") != "api":
        return None
    return credential_token(entry.get("key"))


# --- the browser session ------------------------------------------------------------


def console_status(ctx: Context, cookie: str, workspace: str) -> list[dict[str, Any] | None]:
    status = console_get(ctx, cookie, CONSOLE_GO_STATUS, workspace)
    if is_null_status(status):
        raise OpenCodeError("nosub", NO_SUBSCRIPTION)
    quota = parse_console_go(status, ctx)
    if quota is None:
        raise OpenCodeError("parse", "Invalid OpenCode Go Console usage payload")
    return quota_windows(quota["rolling"], quota["weekly"], quota["monthly"])


def legacy_status(ctx: Context, cookie: str, workspace: str) -> list[dict[str, Any] | None]:
    """The server-rendered /workspace/<id>/go page of a workspace not yet migrated."""
    text = page_text(ctx, cookie, f"{BASE}/workspace/{workspace}/go")
    try:
        parsed = parse_console_go(json.loads(text), ctx)
    except ValueError:
        parsed = None
    parsed = parsed or parse_subscription_json(text, ctx, requires_weekly=False)
    if parsed:
        return quota_windows(parsed["rolling"], parsed["weekly"], parsed["monthly"])
    rolling = (legacy_percent("rollingUsage", text), legacy_reset("rollingUsage", text, ctx))
    if None in rolling:
        raise OpenCodeError("parse", "OpenCode Go usage fields are missing")
    weekly = (legacy_percent("weeklyUsage", text), legacy_reset("weeklyUsage", text, ctx))
    monthly = (legacy_percent("monthlyUsage", text), legacy_reset("monthlyUsage", text, ctx))
    return quota_windows(rolling, None if None in weekly else weekly, None if monthly[0] is None else monthly)


def legacy_balance(ctx: Context, cookie: str, workspace: str) -> float | None:
    text = legacy_billing_text(ctx, cookie, workspace)
    if not has_customer(text):
        return None
    raw = payload_number("balance", text)
    return None if raw is None else raw / USD_SCALE


def zen_balance(ctx: Context, cookie: str, workspace: str) -> float | None:
    return with_legacy_fallback(
        cookie,
        lambda: console_balance(console_get(ctx, cookie, CONSOLE_BILLING, workspace)),
        lambda: legacy_balance(ctx, cookie, workspace),
        usable=lambda value: value is not None,
    )


def optional_balance(ctx: Context, cookie: str, workspace: str) -> dict[str, Any] | None:
    try:
        return balance("zen", "Zen balance", zen_balance(ctx, cookie, workspace), "USD")
    except OpenCodeError:
        return None


def web_usage(ctx: Context, cookie: str, override: str | None) -> dict[str, Any]:
    workspace = resolve_workspace(ctx, cookie, override, requires_console_cookie=False)
    try:
        windows = with_legacy_fallback(
            cookie,
            lambda: console_status(ctx, cookie, workspace),
            lambda: legacy_status(ctx, cookie, workspace),
        )
    except OpenCodeError as status_error:
        # No subscription (or no usage fields on the legacy page): a prepaid
        # Zen balance alone is still worth showing.
        missing = status_error.kind == "parse" and "missing" in status_error.message
        if status_error.kind != "nosub" and not missing:
            raise
        amount = zen_balance(ctx, cookie, workspace)
        if amount is None:
            raise
        return ok(balances=[balance("zen", "Zen balance", amount, "USD")])
    return ok(windows, balances=[optional_balance(ctx, cookie, workspace)])


def workspace_of(ctx: Context) -> tuple[str | None, bool]:
    raw = ctx.setting("workspaceId", ("CODEXBAR_OPENCODEGO_WORKSPACE_ID",))
    return normalize_workspace(raw), bool(raw)


def fetch(ctx: Context) -> dict[str, Any] | None:
    api_key = ctx.secret("apiKey", env=("OPENCODE_API_KEY",))
    raw_cookie = ctx.cookie(COOKIE_DOMAINS, required=SESSION_COOKIES)
    cookie = request_cookie(raw_cookie)
    override, scoped = workspace_of(ctx)
    scoped = scoped or bool(ctx.setting("cookie"))

    api_record = None
    if api_key:
        api_record = api_usage(ctx, api_key)
        if api_record["state"] == "ok":
            if cookie:
                try:
                    workspace = resolve_workspace(ctx, cookie, override, requires_console_cookie=False)
                    found = optional_balance(ctx, cookie, workspace)
                except OpenCodeError:
                    found = None
                if found:
                    api_record["balances"].append(found)
            return api_record

    web_record = None
    if cookie:
        try:
            return web_usage(ctx, cookie, override)
        except OpenCodeError as web_error:
            web_record = web_error.record("OpenCode Go")
            if web_error.kind == "nosub":
                web_record = error(NO_SUBSCRIPTION)
    elif raw_cookie:
        web_record = unauthenticated("The opencode.ai cookie has no session; paste a fresh one")

    # A configured key never borrows the CLI account, and neither does a
    # request scoped to a pasted cookie or a workspace.
    if api_record is not None:
        return api_record
    if not scoped:
        try:
            token = cli_credential(ctx)
        except CredentialError:
            return web_record or unauthenticated("The OpenCode CLI login is unreadable or expired; sign in again with opencode")
        if token:
            cli_record = api_usage(ctx, token)
            if cli_record["state"] == "ok" or web_record is None:
                return cli_record
    return web_record
