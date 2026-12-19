# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's llmman.ts (https://github.com/steipete/CodexBar, MIT).
"""llmman: how much of a local model daemon's memory loaded models occupy.

`llmman serve` reports its model memory and the loaded and stored models (all
in bytes) at /llmman/node. That is a gauge, not a quota: memory frees as idle
models unload, so the window has no reset.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ._sdk import Context, endpoint_url, error, failure, num, ok, strip_v1, unauthenticated, window

SPEC = {
    "id": "llmman",
    "name": "llmman",
    "shortName": "L",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://github.com/llmmanorg/llmman",
    "defaultDetail": "Start the llmman daemon with llmman serve",
    "auth": "local",
    "setup": "llmman on PATH, or baseUrl in providers.json (or LLMMAN_HOST); default http://127.0.0.1:17434; apiKey or LLMMAN_API_KEY if the daemon requires keys",
    "source": "GET {daemon}/llmman/node",
    "values": "Model memory used by loaded models (%); loaded model count and size",
    "icon": None,
}

DEFAULT_BASE = "http://127.0.0.1:17434"
DEFAULT_PORT = 17434


def daemon_url(raw: str) -> str | None:
    """llmman's own LLMMAN_HOST rules: a bare host is HTTP on port 17434, and
    0.0.0.0 means this machine."""
    text = raw.strip()
    if not text or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        return None
    bare = "://" not in text
    try:
        parts = urlsplit(f"http://{text}" if bare else text)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname
    if not host or parts.username is not None or parts.password is not None or port == 0:
        return None
    if host == "0.0.0.0":
        host = "127.0.0.1"
    if bare and port is None:
        port = DEFAULT_PORT
    netloc = f"[{host}]" if ":" in host else host
    parts = parts._replace(netloc=f"{netloc}:{port}" if port is not None else netloc)
    base = endpoint_url(urlunsplit(parts), http="private")
    return strip_v1(base) if base else None


def size(value: float) -> str:
    if value < 1e3:
        return f"{int(value)} B"
    unit, scale = ("GB", 1e9) if value >= 1e9 else ("MB", 1e6) if value >= 1e6 else ("kB", 1e3)
    return f"{value / scale:,.1f} {unit}"


def models(value: Any) -> list[float] | None:
    if not isinstance(value, dict):
        return None
    sizes = [num(item) for item in value.values()]
    return None if any(item is None for item in sizes) else sizes


def fetch(ctx: Context) -> dict[str, Any] | None:
    raw = ctx.setting("baseUrl", ("LLMMAN_HOST",))
    key = ctx.secret("apiKey", env=("LLMMAN_API_KEY",))
    if not raw and not key and ctx.config.get("enabled") is not True and not ctx.which("llmman"):
        return None
    base = daemon_url(str(raw)) if raw else DEFAULT_BASE
    if base is None:
        return error("llmman baseUrl must be HTTPS (HTTP only on a private network), without credentials or a query")

    response = ctx.get(f"{base}/llmman/node", bearer=key, timeout=5)
    if response.error:
        return error("llmman is not reachable; start it with llmman serve")
    if response.status in (401, 403):
        if not key:
            return unauthenticated("llmman requires an API key; set apiKey in providers.json or LLMMAN_API_KEY")
        return unauthenticated("llmman rejected the API key")
    if response.status != 200:
        if response.status == 429 or response.status >= 500:
            return failure(response, "llmman node request")
        return error(f"Not an llmman daemon (HTTP {response.status})")
    node = response.data
    memory = num(node.get("memory")) if isinstance(node, dict) else None
    loaded = models(node.get("loaded")) if isinstance(node, dict) else None
    if memory is None or loaded is None:
        return error("llmman returned an unrecognized node report")

    in_use = sum(loaded)
    gauge = window("memory", "Memory", used_percent=in_use / memory * 100) if memory > 0 else None
    count = len(loaded)
    detail = f"{count} model{'s' if count != 1 else ''} loaded · {size(in_use)}"
    if memory > 0:
        detail += f" of {size(memory)}"
    return ok([gauge], detail=detail)
