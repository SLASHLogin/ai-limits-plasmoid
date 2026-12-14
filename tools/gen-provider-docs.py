#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the provider-module sections of the docs from each SPEC.

    tools/gen-provider-docs.py          # rewrite in place
    tools/gen-provider-docs.py --check  # exit 1 if anything is stale

Rewrites the text between "<!-- BEGIN provider-modules -->" and
"<!-- END provider-modules -->" in docs/provider-support.md,
THIRD_PARTY_NOTICES.md, and TRADEMARKS.md, so a provider module is the one
place its documentation lives.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = ROOT / "package/contents/tools/providers"
BEGIN, END = "<!-- BEGIN provider-modules -->", "<!-- END provider-modules -->"
AUTH = {"api": "API key", "oauth": "OAuth login", "cli": "CLI", "local": "Local files", "web": "Browser session"}


def specs() -> list[dict]:
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(
        "ailimits_providers", PROVIDERS / "__init__.py", submodule_search_locations=[str(PROVIDERS)])
    package = importlib.util.module_from_spec(spec)
    sys.modules["ailimits_providers"] = package
    spec.loader.exec_module(package)
    found = []
    for path in sorted(PROVIDERS.glob("[!_]*.py")):
        module = importlib.import_module(f"ailimits_providers.{path.stem}")
        found.append(module.SPEC)
    return sorted(found, key=lambda item: item["name"].lower())


def cell(text: object) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ")


def support_table(items: list[dict]) -> str:
    rows = ["| Provider | Sign-in | Values shown | Setup | Source |", "| --- | --- | --- | --- | --- |"]
    for item in items:
        rows.append("| [{}]({}) | {} | {} | {} | {} |".format(
            cell(item["name"]), item["url"], AUTH.get(item.get("auth"), cell(item.get("auth"))),
            cell(item.get("values")), cell(item.get("setup")), cell(item.get("source"))))
    return "\n".join(rows)


def notices_table(items: list[dict]) -> str:
    rows = ["| File | Source | License |", "| --- | --- | --- |"]
    for item in items:
        icon = item.get("icon")
        if icon:
            rows.append(f"| `{item['symbol']}` | {cell(icon.get('from'))} | {cell(icon.get('license'))} |")
    return "\n".join(rows)


def trademarks_table(items: list[dict]) -> str:
    rows = ["| File | Mark | Owner |", "| --- | --- | --- |"]
    for item in items:
        icon = item.get("icon")
        if icon:
            rows.append(f"| `package/contents/icons/{item['symbol']}` | {cell(icon.get('mark'))} | {cell(icon.get('owner'))} |")
    return "\n".join(rows)


def replace(path: Path, body: str, check: bool) -> bool:
    text = path.read_text(encoding="utf-8")
    start, end = text.index(BEGIN) + len(BEGIN), text.index(END)
    updated = text[:start] + "\n" + body + "\n" + text[end:]
    if updated == text:
        return True
    if not check:
        path.write_text(updated, encoding="utf-8")
    return False


def main() -> int:
    check = "--check" in sys.argv[1:]
    items = specs()
    fresh = [
        replace(ROOT / "docs/provider-support.md", support_table(items), check),
        replace(ROOT / "THIRD_PARTY_NOTICES.md", notices_table(items), check),
        replace(ROOT / "TRADEMARKS.md", trademarks_table(items), check),
    ]
    if check and not all(fresh):
        print("provider docs are stale: run tools/gen-provider-docs.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
