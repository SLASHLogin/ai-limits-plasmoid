# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's zed.js and ZedStatusProbe.swift (https://github.com/steipete/CodexBar, MIT).
"""Zed: the plan's edit-prediction quota and, from a browser session, token spend.

Two sources, as in CodexBar:

- editor: GET cloud.zed.dev/client/users/me with the editor's own sign-in,
  sent as "Authorization: <user id> <access token>". CodexBar reads that pair
  from the macOS Keychain. On Linux Zed keeps it in the Secret Service under
  the label "zed-github-account" (attributes url, username), so it is read
  with `secret-tool search`; `userId` + `accessToken` in providers.json
  override it.
- web: GET cloud.zed.dev/frontend/billing/usage with a zed.dev browser
  session cookie (pasted, or imported when browser cookies are enabled). It
  adds the token spend and its spending limit.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from ._sdk import Context, dig, error, failure, num, ok, unauthenticated, window

SPEC = {
    "id": "zed",
    "name": "Zed",
    "shortName": "Z",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://zed.dev/account",
    "defaultDetail": "Sign in to the Zed editor, or add a zed.dev cookie, to read usage",
    "auth": "oauth",
    "setup": "Zed editor sign-in (Secret Service, read with secret-tool), or userId + accessToken in providers.json; "
             "or a zed.dev cookie (zed.session) for token spend",
    "source": "GET https://cloud.zed.dev/client/users/me (editor) or /frontend/billing/usage (browser session)",
    "values": "Edit predictions used of the plan's limit, token spend against its limit (browser session), plan",
    "icon": None,
}

DEFAULT_SERVER = "https://zed.dev"
CLOUD_API = "https://cloud.zed.dev/client/users/me"
BILLING_API = "https://cloud.zed.dev/frontend/billing/usage"
TRUSTED_SERVERS = {DEFAULT_SERVER, "https://staging.zed.dev"}
KEYRING_LABEL = "zed-github-account"


def text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def editor_servers(ctx: Context) -> tuple[str, str | None]:
    """(the credential's service URL, the API URL) per Zed's settings.json.

    A custom server must be HTTPS and store its credential under the same
    URL, so a settings change cannot forward a token to another host.
    """
    settings = ctx.read_json(ctx.config_home / "zed" / "settings.json")
    settings = settings if isinstance(settings, dict) else {}
    server = text(settings.get("server_url")) or DEFAULT_SERVER
    service = text(settings.get("credentials_url")) or server
    if server in TRUSTED_SERVERS:
        return service, CLOUD_API
    parts = urlsplit(server)
    if service != server or parts.scheme.lower() != "https" or not parts.hostname:
        return service, None
    return service, server.rstrip("/") + "/client/users/me"


def zed_installed(ctx: Context) -> bool:
    """Whether Zed has ever run here: its config or data directory, or the
    editor on PATH. Only then is the Secret Service asked for its sign-in,
    so a locked keyring does not prompt everyone else on every refresh."""
    return (ctx.config_home / "zed").is_dir() or (ctx.data_home / "zed").is_dir() \
        or bool(ctx.which("zed") or ctx.which("zeditor"))


def keyring_items(output: str, errors: str) -> list[dict[str, str]]:
    """secret-tool search output, one dict per "[/org/freedesktop/...]" item.

    Depending on the version, attributes land on stderr while label and
    secret land on stdout; both streams carry the item's path header, so
    their lines are joined per item rather than across items.
    """
    items: dict[str, dict[str, str]] = {}
    for stream in (output, errors):
        current: str | None = None
        for line in stream.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                current = stripped
                items.setdefault(current, {})
                continue
            key, sep, value = line.partition(" = ")
            if sep and current is not None:
                items[current].setdefault(key.strip(), value.strip())
    return list(items.values())


def keyring_credentials(ctx: Context, service: str) -> tuple[str, str] | None:
    """The (user id, access token) Zed stored in the Secret Service."""
    if not zed_installed(ctx) or not ctx.which("secret-tool"):
        return None
    # --all: without it secret-tool prints only the first match, which may
    # be a browser's saved zed.dev login rather than the editor's item.
    result = ctx.run(["secret-tool", "search", "--all", "url", service])
    if result is None or result.returncode != 0:
        return None
    for item in keyring_items(result.stdout, result.stderr):
        user_id, token = item.get("attribute.username"), item.get("secret")
        if item.get("label") == KEYRING_LABEL and user_id and token:
            return user_id, token
    return None


def plan_label(value: Any) -> str | None:
    plan = text(value)
    if not plan:
        return None
    return " ".join(word[:1].upper() + word[1:].lower() for word in plan.replace("_", " ").split())


def predictions_window(predictions: Any, reset_at: Any = None, *, null_is_unlimited: bool = False) -> tuple[Any, bool]:
    """(the edit-prediction window or None, whether the plan is unlimited)."""
    if not isinstance(predictions, dict):
        return None, False
    raw = predictions.get("limit")
    if raw == "unlimited" or (raw is None and null_is_unlimited):
        return None, True
    limit = num(raw.get("limited")) if isinstance(raw, dict) else num(raw)
    used = num(predictions.get("used"))
    if limit is None or limit <= 0 or used is None:
        return None, False
    return window("predictions", "Predictions", used=min(used, limit), limit=limit, reset_at=reset_at), False


def fetch_web(ctx: Context, cookie: str) -> dict[str, Any]:
    response = ctx.get(BILLING_API, headers={"Cookie": cookie})
    if response.status in (401, 403):
        return unauthenticated("Zed browser session expired; sign in to zed.dev again or update the cookie")
    if not response.ok:
        return failure(response, "Zed billing request")
    root = response.data
    usage = dig(root, "current_usage")
    if not isinstance(usage, dict):
        return error("Could not parse the Zed billing response")
    predictions, unlimited = predictions_window(usage.get("edit_predictions"), null_is_unlimited=True)
    spend = usage.get("token_spend") if isinstance(usage.get("token_spend"), dict) else {}
    spent = num(spend.get("spend_in_cents"))
    cap = num(spend.get("limit_in_cents"))
    spend_window = None
    parts = [plan_label(dig(root, "plan"))]
    if spent is not None and cap is not None and cap > 0:
        spend_window = window("spend", "Spend", used=spent / 100, limit=cap / 100, currency="USD")
    elif spent is not None:
        parts.append(f"${spent / 100:.2f} spent")
    if unlimited:
        parts.append("unlimited predictions")
    return ok([predictions, spend_window], detail=" · ".join(part for part in parts if part) or None)


def fetch_editor(ctx: Context, api_url: str, user_id: str, token: str) -> dict[str, Any]:
    response = ctx.get(api_url, headers={"Authorization": f"{user_id} {token}"})
    if response.status in (401, 403):
        return unauthenticated("Zed credentials are invalid or expired; sign in to Zed again")
    if not response.ok:
        return failure(response, "Zed usage request")
    plan = dig(response.data, "plan")
    if not isinstance(plan, dict):
        return error("Could not parse the Zed usage response")
    cycle_end = dig(plan, "subscription_period", "ended_at")
    predictions, unlimited = predictions_window(dig(plan, "usage", "edit_predictions"), cycle_end)
    parts = [plan_label(plan.get("plan_v3"))]
    if unlimited:
        parts.append("unlimited predictions")
    if plan.get("has_overdue_invoices") is True:
        parts.append("overdue invoices")
    return ok([predictions], detail=" · ".join(part for part in parts if part) or None)


def fetch(ctx: Context) -> dict[str, Any] | None:
    cookie = ctx.cookie(["zed.dev"], required=["zed.session"])
    if cookie:
        return fetch_web(ctx, cookie)

    service, api_url = editor_servers(ctx)
    user_id = ctx.setting("userId")
    token = ctx.secret("accessToken")
    if user_id and token:
        credentials = (str(user_id), token)
    else:
        credentials = keyring_credentials(ctx, service)
    if credentials is None:
        return None
    if api_url is None:
        return error("Zed custom servers must use HTTPS and store credentials under the same server URL")
    return fetch_editor(ctx, api_url, *credentials)
