# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's WayfinderUsageFetcher.swift (https://github.com/steipete/CodexBar, MIT).
"""Wayfinder: health and savings of a local LLM router gateway.

The gateway (default http://127.0.0.1:8088) has no quota: it routes each
prompt to a cheap or a dear tier. Its read-only endpoints report health and
what that routing saved over 30 days, so this row carries no window or
balance, only a short detail line. Prompts never pass through here.
"""

from __future__ import annotations

from typing import Any

from ._b3 import endpoint_url, usd
from ._sdk import Context, error, num, ok

SPEC = {
    "id": "wayfinder",
    "name": "Wayfinder",
    "shortName": "W",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://github.com/itsthelore/wayfinder-router",
    "defaultDetail": "Start the Wayfinder gateway with wayfinder-router serve",
    "auth": "local",
    "setup": "wayfinder-router on PATH, or baseUrl in providers.json (or WAYFINDER_GATEWAY_URL); default http://127.0.0.1:8088",
    "source": "GET {gateway}/healthz, /router/models, /v1/savings?period=30d",
    "values": "Gateway health, 30-day requests and savings vs the dearest route (detail only; no quota)",
    "icon": None,
}

DEFAULT_BASE = "http://127.0.0.1:8088"
UNREACHABLE = "Wayfinder gateway not reachable; start it with wayfinder-router serve"


def status_text(health: dict[str, Any], dry_run: bool) -> str:
    if health.get("offline") is True:
        return "Offline mode"
    if dry_run:
        return "Dry run"
    if health.get("status") == "degraded":
        missing = health.get("missing_keys") if isinstance(health.get("missing_keys"), list) else []
        if not missing:
            return "Degraded"
        return f"Degraded, {len(missing)} key{'s' if len(missing) != 1 else ''} missing"
    return "Gateway up"


def percent(value: float) -> str:
    return f"{value:.0f}%" if value == round(value) else f"{value:.1f}%"


def fetch(ctx: Context) -> dict[str, Any] | None:
    raw = ctx.setting("baseUrl", ("WAYFINDER_GATEWAY_URL",))
    if not raw and ctx.config.get("enabled") is not True and not ctx.which("wayfinder-router"):
        return None
    base = endpoint_url(raw or DEFAULT_BASE, http="loopback")
    if base is None:
        return error("Wayfinder baseUrl must be HTTPS (HTTP only on loopback)")

    answers = {}
    for name, path in (("health", "/healthz"), ("models", "/router/models"), ("savings", "/v1/savings?period=30d")):
        response = ctx.get(base + path, timeout=5)
        if response.error:
            return error(UNREACHABLE)
        if not response.ok:
            return error(f"Wayfinder gateway returned HTTP {response.status}")
        if not isinstance(response.data, dict):
            return error("Wayfinder gateway answered with an unexpected format")
        answers[name] = response.data

    savings = answers["savings"]
    parts = [status_text(answers["health"], answers["models"].get("dry_run") is True)]
    requests = num(savings.get("requests")) or 0
    if requests > 0:
        parts.append(f"{int(requests):,} requests/30d")
        saved, share = num(savings.get("saved")) or 0, num(savings.get("saved_pct")) or 0
        if saved > 0:
            # Unpriced gateways report savings in relative units, never dollars.
            amount = ("<$0.01" if saved < 0.01 else usd(saved)) + " " if savings.get("priced") is True else ""
            parts.append(f"saved {amount}({percent(share)})" if amount else f"saved {percent(share)}")
    return ok(detail=" · ".join(parts), source_url=f"{base}/router")
