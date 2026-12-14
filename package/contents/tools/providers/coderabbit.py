# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's CodeRabbitCLIProbe.swift and CodeRabbitUsageParser.swift
# (https://github.com/steipete/CodexBar, MIT).
"""CodeRabbit: review count and billing-period reset from `coderabbit usage`.

The CLI owns the login; its report has no quota denominator, so nothing here
becomes a window. The review count and period reset go into the detail line.
"""

from __future__ import annotations

import os
import re
from typing import Any

from ._sdk import Context, error, ok, unauthenticated

SPEC = {
    "id": "coderabbit",
    "name": "CodeRabbit",
    "shortName": "R",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://app.coderabbit.ai",
    "defaultDetail": "Install the CodeRabbit CLI and run coderabbit auth login",
    "auth": "cli",
    "setup": "coderabbit CLI on PATH (or cliPath / CODERABBIT_CLI_PATH), signed in with coderabbit auth login",
    "source": "coderabbit usage",
    "values": "Reviews this billing period and the period reset date (no quota)",
    "icon": None,
}

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SIGNED_OUT = ("not authenticated", "please log in", "auth login", "authentication required", "unauthorized", "no session found")


def executable(ctx: Context) -> tuple[str | None, bool]:
    """The CLI to run, and whether an explicit override was given."""
    override = ctx.setting("cliPath", ("CODERABBIT_CLI_PATH",))
    if isinstance(override, str) and override:
        path = ctx.path(override)
        return (str(path) if path.is_file() and os.access(path, os.X_OK) else None), True
    found = ctx.which("coderabbit")
    if found:
        return found, False
    local = ctx.path("~/.local/bin/coderabbit")
    if local.is_file() and os.access(local, os.X_OK):
        return str(local), False
    return None, False


def looks_signed_out(text: str) -> bool:
    lower = text.lower()
    return any(marker in lower for marker in SIGNED_OUT)


def parse(text: str) -> dict[str, Any]:
    text = ANSI.sub("", text)
    fields: dict[str, str] = {}
    for line in text.splitlines():
        label, sep, value = line.partition(":")
        label, value = label.strip().lower(), value.strip()
        if sep and value and label not in fields:
            fields[label] = value
    reviews = fields.get("your reviews")
    count = int(reviews) if reviews and reviews.isdigit() else None
    if count is None and "usage billing" not in fields and "period resets" not in fields:
        if looks_signed_out(text):
            return unauthenticated("Not signed in to CodeRabbit; run coderabbit auth login")
        return error("Could not read reviews or billing period from coderabbit usage")
    parts = []
    if fields.get("plan"):
        parts.append(fields["plan"])
    if count is not None:
        parts.append(f"{count} review{'' if count == 1 else 's'} this period")
    if fields.get("period resets"):
        parts.append(f"resets {fields['period resets']}")
    # No denominator: ok() reports this as "unknown" with the detail line.
    return ok(detail=" · ".join(parts))


def fetch(ctx: Context) -> dict[str, Any] | None:
    path, explicit = executable(ctx)
    if not path:
        return error("CODERABBIT_CLI_PATH is not an executable file") if explicit else None
    env = dict(ctx.env)
    env["CODERABBIT_CLI_DISABLE_AUTO_UPDATE"] = "true"
    env["NO_COLOR"] = "1"
    result = ctx.run([path, "usage"], timeout=15, env=env)
    if result is None:
        return error("coderabbit usage could not be started or timed out")
    if result.returncode != 0:
        if looks_signed_out(result.stderr + result.stdout):
            return unauthenticated("Not signed in to CodeRabbit; run coderabbit auth login")
        return error(f"coderabbit usage failed (exit {result.returncode})")
    return parse(result.stdout + "\n" + result.stderr)
