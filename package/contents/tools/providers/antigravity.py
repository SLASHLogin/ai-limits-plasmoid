# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Antigravity: model quota from the running desktop app's language server.

The Antigravity desktop app starts a language server bound to 127.0.0.1 and
records its ports and CSRF token in ~/.gemini/antigravity/daemon/*.json.
GetUserStatus returns per-model quotaInfo {remainingFraction, resetTime}
(proto3 JSON, which omits zero values). Models share a quota pool per vendor
(Gemini, Claude, ...), so they are folded into one percent window per family
at the tightest model and earliest reset.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._sdk import Context, Response, dig, error, num, ok, unauthenticated, unknown, window

SPEC = {
    "id": "antigravity",
    "name": "Antigravity",
    "shortName": "V",
    "symbol": "antigravity-symbolic.svg",
    "url": "https://antigravity.google",
    "defaultDetail": "Open Antigravity to read model quota",
    "auth": "local",
    "setup": "Running Antigravity desktop app (~/.gemini/antigravity/daemon/*.json)",
    "source": "POST https://127.0.0.1:<port>/exa.language_server_pb.LanguageServerService/GetUserStatus",
    "values": "One percent window per model vendor (Gemini, Claude) at its tightest model, with reset times; plan tier",
    "independentPools": True,
    "icon": {
        "from": "[Lobe Icons](https://github.com/lobehub/lobe-icons), `@lobehub/icons-static-svg` (`antigravity.svg`)",
        "license": "MIT",
        "mark": "Antigravity mark",
        "owner": "Google LLC",
    },
}

DAEMON_DIR = "~/.gemini/antigravity/daemon"
STATUS_RPC = "/exa.language_server_pb.LanguageServerService/GetUserStatus"
FAMILIES = {"gemini": "Gemini", "claude": "Claude", "gpt": "GPT"}
REQUEST_BODY = {"metadata": {"ideName": "antigravity", "extensionName": "antigravity", "locale": "en"}}


def valid_port(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 65536:
        return None
    return value


def server_process_alive(ctx: Context, pid: int) -> bool:
    """Whether `pid` is still an Antigravity language server of this user."""
    if not ctx.process_alive(pid):
        return False
    cmdline = ctx.process_cmdline(pid)
    if cmdline is None:
        return True
    if not cmdline:
        return False
    lower = cmdline.lower()
    return b"language_server" in lower or b"antigravity" in lower


def discover_servers(ctx: Context) -> tuple[bool, list[dict[str, Any]]]:
    """(daemon_dir_present, live Antigravity servers sorted newest first)."""
    directory = ctx.path(DAEMON_DIR)
    if not directory.is_dir():
        return False, []
    try:
        candidates = list(directory.glob("*.json"))
    except OSError:
        return True, []

    def written(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    servers: list[dict[str, Any]] = []
    for path in sorted(candidates, key=written, reverse=True):
        record = ctx.read_json(path)
        if not isinstance(record, dict):
            continue
        pid = record.get("pid")
        token = record.get("csrfToken")
        if isinstance(pid, bool) or not isinstance(pid, int) or not server_process_alive(ctx, pid):
            continue
        # The token travels as an HTTP header, which must be printable ASCII.
        if not isinstance(token, str) or not token or not all(" " < c < "\x7f" for c in token):
            continue
        https_port = valid_port(record.get("httpsPort"))
        http_port = valid_port(record.get("httpPort"))
        if https_port is None and http_port is None:
            continue
        servers.append({"httpsPort": https_port, "httpPort": http_port, "csrfToken": token})
    return True, servers


def query_server(ctx: Context, server: dict[str, Any]) -> Response:
    """Query one daemon server: HTTPS first, falling back to plain HTTP."""
    headers = {
        "Connect-Protocol-Version": "1",
        "X-Codeium-Csrf-Token": server["csrfToken"],
    }
    response = Response(0, error="No language server port")
    for scheme, port in (("https", server.get("httpsPort")), ("http", server.get("httpPort"))):
        if port is None:
            continue
        response = ctx.loopback_post(
            f"{scheme}://127.0.0.1:{port}{STATUS_RPC}",
            headers=headers,
            json_body=REQUEST_BODY,
        )
        if response.error is None and (not response.ok or response.data is not None):
            return response
    return response


def model_family(config: dict[str, Any]) -> tuple[str, str]:
    """The quota pool a model belongs to: (id, label), e.g. ('gemini', 'Gemini')."""
    name = config.get("modelId")
    if not isinstance(name, str) or not name.strip():
        name = config.get("label")
    key = ""
    if isinstance(name, str) and name.strip():
        key = re.split(r"[-_\s]", name.strip().lower(), maxsplit=1)[0]
    if not key:
        return "model", "Model"
    return key, FAMILIES.get(key, key.capitalize())


def parse_reset(value: Any) -> datetime | None:
    """resetTime as an aware UTC datetime, or None when it does not parse."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = re.sub(r"(\.\d{6})\d+", r"\1", value.strip().replace("Z", "+00:00"))
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(timezone.utc)


def parse_windows(user: dict[str, Any]) -> list[dict[str, Any]]:
    """One percent window per model family, at its tightest model."""
    configs = dig(user, "cascadeModelConfigData", "clientModelConfigs")
    if not isinstance(configs, list):
        return []
    pools: dict[str, dict[str, Any]] = {}
    for config in configs:
        if not isinstance(config, dict):
            continue
        quota = config.get("quotaInfo")
        if not isinstance(quota, dict):
            continue
        reset_at = parse_reset(quota.get("resetTime"))
        raw_fraction = quota.get("remainingFraction")
        if raw_fraction is None:
            # proto3 JSON omits a field at its zero value: a quota with a
            # parseable reset time and no fraction is exhausted. Without a
            # readable reset time nothing is known about it.
            if reset_at is None:
                continue
            raw_fraction = 0
        fraction = num(raw_fraction)
        if fraction is None:
            continue
        fraction = min(1.0, float(fraction))
        key, label = model_family(config)
        pool = pools.get(key)
        if (
            pool is None
            or fraction < pool["fraction"]
            or (
                fraction == pool["fraction"]
                and reset_at is not None
                and (pool["resetAt"] is None or reset_at < pool["resetAt"])
            )
        ):
            pools[key] = {"label": label, "fraction": fraction, "resetAt": reset_at}

    windows: list[dict[str, Any]] = []
    for key, pool in pools.items():
        item = window(
            key,
            pool["label"],
            used_percent=round((1 - pool["fraction"]) * 100, 2),
            reset_at=pool["resetAt"],
        )
        if item:
            windows.append(item)
    return windows


def plan_detail(user: dict[str, Any]) -> str:
    tier_name = dig(user, "userTier", "name")
    if isinstance(tier_name, str) and tier_name.strip():
        return tier_name.strip()
    plan_name = dig(user, "planStatus", "planInfo", "planName")
    if isinstance(plan_name, str) and plan_name.strip():
        return f"Antigravity {plan_name.strip()}"
    return "Antigravity model quota"


def fetch(ctx: Context) -> dict[str, Any] | None:
    installed, servers = discover_servers(ctx)
    if not installed and ctx.config.get("enabled") is not True:
        return None
    if not servers:
        return unauthenticated(SPEC["defaultDetail"])

    # The newest server is the one the app is most likely running, so when
    # none answers with model quota, its failure is the one reported.
    first_failure: Response | None = None
    matched_user: dict[str, Any] | None = None
    matched_windows: list[dict[str, Any]] = []
    for server in servers:
        response = query_server(ctx, server)
        payload = response.data
        # A reused port can answer 200 with something that is not the app,
        # and a signed-out or still-starting server answers without quota;
        # either way the next server may still have it.
        if response.error is None and response.ok and isinstance(payload, dict):
            candidate = payload.get("userStatus")
            if isinstance(candidate, dict):
                candidate_windows = parse_windows(candidate)
                if candidate_windows:
                    matched_user = candidate
                    matched_windows = candidate_windows
                    break
        if first_failure is None:
            first_failure = response

    if matched_user is None:
        assert first_failure is not None
        if first_failure.error:
            return error("Antigravity quota request failed")
        if first_failure.status in (401, 403):
            return error("Antigravity refused the quota request")
        if not first_failure.ok:
            return error(f"Antigravity quota request failed ({first_failure.status})")
        payload = first_failure.data
        if not isinstance(payload, dict):
            return error("Antigravity quota request failed")
        if not isinstance(payload.get("userStatus"), dict):
            return unauthenticated("Sign in to Antigravity to read model quota")
        return unknown("Antigravity returned no model quota")

    return ok(matched_windows, detail=plan_detail(matched_user))
