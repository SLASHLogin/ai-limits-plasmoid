# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
# Ported from CodexBar's JetBrainsStatusProbe.swift, JetBrainsIDEDetector.swift, and JetBrainsQuotaLogReader.swift
# (https://github.com/steipete/CodexBar, MIT).
"""JetBrains AI: the monthly AI credits, read from the IDE's own files.

The IDE persists its quota in <config>/<IDE><version>/options/
AIAssistantQuotaManager2.xml (Linux: ~/.config/JetBrains, ~/.local/share/
JetBrains, ~/.config/Google for Android Studio); the most recently written
one wins. It writes that file rarely, so a quota record in the same
installation's idea.log (~/.cache/<vendor>/<IDE>/log/idea.log) replaces it
when the log is newer. Nothing is sent anywhere.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ElementTree
from datetime import datetime
from pathlib import Path
from typing import Any

from ._sdk import Context, balance, error, iso, ok, window

SPEC = {
    "id": "jetbrains",
    "name": "JetBrains AI",
    "shortName": "J",
    "symbol": "codex-generic-symbolic.svg",
    "url": "https://account.jetbrains.com/licenses",
    "defaultDetail": "Use AI Assistant in a JetBrains IDE to record its quota",
    "auth": "local",
    "setup": "automatic: a JetBrains IDE with AI Assistant (options/AIAssistantQuotaManager2.xml under "
             "~/.config/JetBrains); optional ideBasePath in providers.json to pick one IDE",
    "source": "AIAssistantQuotaManager2.xml and the IDE's idea.log",
    "values": "Monthly AI credits used of the tariff allowance, next refill, remaining top-up credits",
    "icon": None,
}

QUOTA_FILE = "AIAssistantQuotaManager2.xml"
UNITS_PER_CREDIT = 100_000
TAIL_BYTES = 4 * 1024 * 1024
IDES = (
    ("IntelliJIdea", "IntelliJ IDEA"), ("PyCharm", "PyCharm"), ("WebStorm", "WebStorm"), ("GoLand", "GoLand"),
    ("CLion", "CLion"), ("DataGrip", "DataGrip"), ("RubyMine", "RubyMine"), ("Rider", "Rider"),
    ("PhpStorm", "PhpStorm"), ("AppCode", "AppCode"), ("Fleet", "Fleet"), ("AndroidStudio", "Android Studio"),
    ("RustRover", "RustRover"), ("Aqua", "Aqua"), ("DataSpell", "DataSpell"),
)

QUOTA_MARKER = "QuotaManager2Impl - New quota state is: "
REFILL_MARKER = "QuotaManager2Impl - New quota refill state is: "
JUNIE_MARKER = "AiaActivationTransmitter - Received message from junie: quota_update:"
DISABLED_ASSISTANT = QUOTA_MARKER + "Error(exception=com.intellij.ml.llm.core.AIAssistantForbiddenException"
NUMBER = r"([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
DETAILS = r"Details\(current=" + NUMBER + r", maximum=" + NUMBER + r", available=" + NUMBER + r"\)"
QUOTA_LINE = re.compile(r"^Available\(current=" + NUMBER + r", maximum=" + NUMBER + r", until=([^,)\s]+), "
                        r"tariffQuota=Quota" + DETAILS + r"(?:, topUpQuota=Quota" + DETAILS + r")?\)$")
JBAI_QUOTA_LINE = re.compile(r"^Available\(quota=JbaiQuota\(license=[^,()]*, current=" + NUMBER + r", maximum="
                             + NUMBER + r", quotaID=JbaiQuotaId\([^()]*\), until=([^,)\s]+), tariffQuota="
                             + DETAILS + r"(?:, topUpQuota=" + DETAILS + r")?\)\)$")
REFILL_LINE = re.compile(r"^Known\(next=([^,)\s]+), tariff=QuotaRefillInfoTariff\(amount=" + NUMBER
                         + r", duration=([^,)\s]+)\)\)$")
JBAI_REFILL_LINE = re.compile(r"^Known\(refill=JbaiQuotaRefill\(tariff=JbaiQuotaTariff\(amount=" + NUMBER
                              + r", period=([^,)\s]+)\), next=([^,)\s]+), last=[^,)\s]+\)\)$")


def amount(value: Any) -> float | None:
    if isinstance(value, dict):
        value = value.get("amount")
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


# --- IDE detection -------------------------------------------------------------


def config_roots(ctx: Context) -> list[tuple[str, Path]]:
    return [("JetBrains", ctx.home / ".config/JetBrains"), ("JetBrains", ctx.home / ".local/share/JetBrains"),
            ("Google", ctx.home / ".config/Google")]


def ide_name(dirname: str) -> str | None:
    lower = dirname.lower()
    for prefix, name in IDES:
        if lower.startswith(prefix.lower()):
            return f"{name} {dirname[len(prefix):] or 'Unknown'}"
    return None


def installed_ides(ctx: Context, with_quota: bool) -> list[tuple[str, Path]]:
    found = []
    for _, root in config_roots(ctx):
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            name = ide_name(entry.name)
            if name and (not with_quota or (entry / "options" / QUOTA_FILE).is_file()):
                found.append((name, entry))
    return found


def mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


# --- the quota XML ---------------------------------------------------------------


def xml_options(path: Path) -> dict[str, str]:
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return {}
    options = {}
    for component in root.iter("component"):
        if component.get("name") == "AIAssistantQuotaManager2":
            for option in component.iter("option"):
                if option.get("name") and option.get("value") is not None:
                    options[option.get("name")] = option.get("value")
    return options


def json_object(text: str | None) -> dict[str, Any] | None:
    try:
        value = json.loads(text) if text else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def quota_from_xml(info: dict[str, Any]) -> dict[str, Any]:
    tariff = info.get("tariffQuota") if isinstance(info.get("tariffQuota"), dict) else {}
    used, maximum = amount(tariff.get("current")), amount(tariff.get("maximum"))
    monthly = used is not None and maximum is not None
    top_up = info.get("topUpQuota") if isinstance(info.get("topUpQuota"), dict) else {}
    return {
        # Monthly values are never paired with totals that include top-ups.
        # A missing value stays None: unknown usage is not zero usage.
        "used": used if monthly else amount(info.get("current")),
        "maximum": maximum if monthly else amount(info.get("maximum")),
        "topUpMaximum": amount(top_up.get("maximum")),
        "topUpAvailable": amount(top_up.get("available")),
    }


# --- idea.log ----------------------------------------------------------------------


def log_path(ctx: Context, base: Path) -> Path | None:
    vendor_dir = base.parent
    for vendor, root in config_roots(ctx):
        if vendor_dir == root:
            return ctx.home / ".cache" / vendor / base.name / "log" / "idea.log"
    return None


def read_tail(path: Path) -> str | None:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            count = min(size, TAIL_BYTES)
            handle.seek(size - count)
            data = handle.read(count)
    except OSError:
        return None
    if len(data) != count or not data.endswith(b"\n"):
        return None
    if size > count:
        newline = data.find(b"\n")
        data = data[newline + 1:] if newline >= 0 else b""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def record(line: str, marker: str) -> tuple[float, str] | None:
    index = line.find(marker)
    if index < 0:
        return None
    try:
        stamp = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S,%f").astimezone().timestamp()
    except ValueError:
        return None
    return stamp, line[index + len(marker):]


def parse_quota_line(line: str) -> tuple[float, dict[str, Any]] | None:
    found = record(line, QUOTA_MARKER)
    if not found:
        return None
    match = QUOTA_LINE.match(found[1]) or JBAI_QUOTA_LINE.match(found[1])
    if not match or iso(match.group(3)) is None:
        return None
    values = [amount(value) for index, value in enumerate(match.groups(), 1) if index != 3 and value is not None]
    if any(value is None or value < 0 for value in values) or values[3] <= 0:
        return None
    quota = {"used": values[2], "maximum": values[3], "topUpMaximum": None, "topUpAvailable": None}
    if len(values) == 8:
        quota["topUpMaximum"], quota["topUpAvailable"] = values[6], values[7]
    return found[0], quota


def parse_junie_line(line: str) -> tuple[float, dict[str, Any]] | None:
    found = record(line, JUNIE_MARKER)
    if not found:
        return None
    update = json_object(found[1])
    tariff = update.get("tariffQuota") if update else None
    if not isinstance(tariff, dict):
        return None
    values = [amount(tariff.get("current")), amount(tariff.get("maximum")), amount(tariff.get("available")),
              amount(update.get("until"))]
    if any(value is None or value < 0 for value in values) or values[1] <= 0:
        return None
    top_up = update.get("topUpQuota") if isinstance(update.get("topUpQuota"), dict) else {}
    return found[0], {"used": values[0], "maximum": values[1], "topUpMaximum": amount(top_up.get("maximum")),
                      "topUpAvailable": amount(top_up.get("available"))}


def parse_refill_line(line: str) -> str | None:
    found = record(line, REFILL_MARKER)
    if not found:
        return None
    match = REFILL_LINE.match(found[1])
    if match:
        next_refill, value = match.group(1), match.group(2)
    else:
        match = JBAI_REFILL_LINE.match(found[1])
        if not match:
            return None
        next_refill, value = match.group(3), match.group(1)
    if amount(value) is None or amount(value) < 0:
        return None
    return iso(next_refill)


def latest_log_entry(content: str) -> tuple[float, dict[str, Any], str | None] | None:
    quota = None
    refill = None
    found_refill = False
    for line in reversed(content.splitlines()):
        if not line or DISABLED_ASSISTANT in line:
            continue
        if QUOTA_MARKER in line or JUNIE_MARKER in line:
            parsed = parse_quota_line(line) if QUOTA_MARKER in line else parse_junie_line(line)
            # An unsupported latest state invalidates the log; never resurrect older quota.
            if parsed is None:
                break
            quota = quota or parsed
        elif not found_refill and REFILL_MARKER in line:
            found_refill = True
            refill = parse_refill_line(line)
        if quota and found_refill:
            break
    if quota is None:
        return None
    return quota[0], quota[1], refill


def log_entry(ctx: Context, base: Path) -> tuple[float, dict[str, Any], str | None] | None:
    path = log_path(ctx, base)
    content = read_tail(path) if path else None
    return latest_log_entry(content) if content else None


# --- the record --------------------------------------------------------------------


def snapshot(quota: dict[str, Any], refill: str | None, ide: str | None) -> dict[str, Any]:
    maximum, used = quota["maximum"], quota["used"]
    monthly = None
    if used is not None and maximum is not None and maximum > 0:
        monthly = window("monthly", "Month", used=min(max(0.0, used) / UNITS_PER_CREDIT, maximum / UNITS_PER_CREDIT),
                         limit=maximum / UNITS_PER_CREDIT, reset_at=refill)
    top_up = None
    top_max, top_left = quota.get("topUpMaximum"), quota.get("topUpAvailable")
    if top_max is not None and top_max > 0 and top_left is not None and top_left >= 0:
        top_up = balance("topup", "Top-up", round(min(top_left, top_max) / UNITS_PER_CREDIT, 2), unit="credits")
    return ok([monthly], balances=[top_up], detail=ide)


def fetch(ctx: Context) -> dict[str, Any] | None:
    custom = ctx.setting("ideBasePath")
    if custom:
        base = ctx.path(str(custom))
        ide = None
    else:
        candidates = installed_ides(ctx, with_quota=True)
        if not candidates:
            # No quota XML anywhere: an IDE may still have logged its quota.
            entries = [(entry, name) for name, path in installed_ides(ctx, with_quota=False)
                       if (entry := log_entry(ctx, path))]
            if not entries:
                return None
            (stamp, quota, refill), name = max(entries, key=lambda item: item[0][0])
            return snapshot(quota, refill, name)
        dated = [(mtime(path / "options" / QUOTA_FILE) or 0, name, path) for name, path in candidates]
        _, ide, base = max(dated, key=lambda item: item[0])

    quota_path = base / "options" / QUOTA_FILE
    entry = log_entry(ctx, base)
    options = xml_options(quota_path)
    info = json_object(options.get("quotaInfo"))
    if info is None:
        if entry:
            return snapshot(entry[1], entry[2], ide)
        if not quota_path.is_file():
            return error("JetBrains AI quota file not found; use AI Assistant in the IDE first")
        return error("Could not parse the JetBrains AI quota file")
    refill = json_object(options.get("nextRefill")) or {}
    modified = mtime(quota_path)
    if entry and modified is not None and entry[0] > modified:
        return snapshot(entry[1], entry[2], ide)
    return snapshot(quota_from_xml(info), iso(refill.get("next")), ide)
