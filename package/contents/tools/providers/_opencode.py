# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""API keys the OpenCode CLI already stores, reused read-only.

OpenCode keeps provider credentials in the `credential` table of
~/.local/share/opencode/opencode.db (older versions: auth.json). A user who
connected OpenRouter in OpenCode then has nothing to set up here. Only plain
API keys are taken; OAuth logins belong to OpenCode. Nothing is written.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from ._sdk import Context


def _key(entry: Any) -> str | None:
    if not isinstance(entry, dict) or entry.get("type") not in {"key", "api"}:
        return None
    key = entry.get("key")
    if not isinstance(key, str) or not key or re.search(r"[\s\x00-\x1f\x7f]", key):
        return None
    return key


def database_path(ctx: Context) -> Path | None:
    """OpenCode's database, where OPENCODE_DB moves it as it does for
    OpenCode itself; None for an in-memory database, which holds nothing."""
    filename = ctx.env.get("OPENCODE_DB") or "opencode.db"
    if filename == ":memory:":
        return None
    return Path(filename) if filename.startswith("/") else ctx.data_home / "opencode" / filename


def stored_key(ctx: Context, integration: str) -> str | None:
    """OpenCode's stored API key for `integration` (e.g. "openrouter")."""
    directory = ctx.data_home / "opencode"
    database = database_path(ctx)
    if database is not None:
        try:
            exists = database.is_file()
        except (OSError, ValueError):
            exists = False
        if exists:
            try:
                connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
            except (OSError, RuntimeError, ValueError, sqlite3.Error):
                return None
            try:
                rows = connection.execute(
                    "SELECT value FROM credential WHERE integration_id = ? AND (active IS NULL OR active = 1) "
                    "ORDER BY active IS NULL, time_updated DESC LIMIT 1", (integration,)).fetchall()
            except sqlite3.Error:
                rows = []
            finally:
                connection.close()
            if rows:
                try:
                    return _key(json.loads(rows[0][0]))
                except (TypeError, ValueError):
                    return None
    legacy: Path = directory / "auth.json"
    entries = ctx.read_json(legacy)
    return _key(entries.get(integration)) if isinstance(entries, dict) else None
