# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fakes for testing provider modules without a network, a browser, or a CLI.

    from testkit import ProviderTestCase, fixture

    class OpenRouterTest(ProviderTestCase):
        provider = "openrouter"

        def test_key_and_credits(self):
            ctx = self.context(
                config={"apiKey": "sk-test"},
                routes={
                    "GET https://openrouter.ai/api/v1/key": fixture("openrouter/key.json"),
                    "GET https://openrouter.ai/api/v1/credits": (200, fixture("openrouter/credits.json")),
                },
            )
            record = self.fetch(ctx)
            self.assertEqual(record["state"], "ok")

A route maps "METHOD URL" (the URL without its query string, or with it to
match exactly) to a body, or to (status, body), or to (status, body, headers).
A body may be a dict/list (sent as JSON), str, or bytes. Unrouted requests
fail the test instead of reaching anything real.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS_DIR = ROOT / "package" / "contents" / "tools" / "providers"
FIXTURES = ROOT / "tests" / "fixtures" / "providers"
PACKAGE = "ailimits_providers"
FIXED_NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _package() -> Any:
    if PACKAGE in sys.modules:
        return sys.modules[PACKAGE]
    spec = importlib.util.spec_from_file_location(
        PACKAGE, PROVIDERS_DIR / "__init__.py", submodule_search_locations=[str(PROVIDERS_DIR)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)
    return module


def load(name: str) -> Any:
    """Import providers/<name>.py (or _sdk, _cookies) as the helper does."""
    _package()
    return importlib.import_module(f"{PACKAGE}.{name}")


sdk = load("_sdk")


def fixture(name: str) -> Any:
    """tests/fixtures/providers/<name>: parsed JSON for .json, else text."""
    path = FIXTURES / name
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else text


class UnroutedRequest(AssertionError):
    pass


class FakeTransport:
    def __init__(self, routes: Mapping[str, Any]) -> None:
        self.routes = dict(routes)
        self.requests: list[dict[str, Any]] = []

    def __call__(self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float) -> Any:
        self.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        key = f"{method} {url}"
        if key not in self.routes:
            key = f"{method} {url.split('?', 1)[0]}"
        if key not in self.routes:
            raise UnroutedRequest(f"unrouted request: {method} {url}")
        answer = self.routes[key]
        if callable(answer):
            answer = answer(method, url, dict(headers), body)
        if isinstance(answer, Exception):
            return sdk.Response(0, error="network request failed", url=url)
        status, payload, response_headers = 200, answer, {}
        if isinstance(answer, tuple):
            status, payload = answer[0], answer[1]
            response_headers = answer[2] if len(answer) > 2 else {}
        if isinstance(payload, (dict, list)):
            raw = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        elif payload is None:
            raw = b""
        else:
            raw = payload
        return sdk.Response(status, raw, dict(response_headers), url=url)

    def header(self, index: int, name: str) -> str | None:
        headers = self.requests[index]["headers"]
        for key, value in headers.items():
            if key.lower() == name.lower():
                return value
        return None


class FakeRunner:
    """Maps a command's argv (joined by spaces) to (returncode, stdout[, stderr])."""

    def __init__(self, commands: Mapping[str, Any]) -> None:
        self.commands = dict(commands)
        self.calls: list[list[str]] = []
        # The environment each call was given (None: inherited).
        self.envs: list[Mapping[str, str] | None] = []

    def __call__(self, argv: Sequence[str], timeout: float, stdin: str | None, env: Mapping[str, str] | None) -> Any:
        self.calls.append(list(argv))
        self.envs.append(dict(env) if env is not None else None)
        key = " ".join(argv)
        if key not in self.commands:
            return None
        answer = self.commands[key]
        if not isinstance(answer, tuple):
            answer = (0, answer)
        returncode, stdout = answer[0], answer[1]
        stderr = answer[2] if len(answer) > 2 else ""
        if isinstance(stdout, (dict, list)):
            stdout = json.dumps(stdout)
        return sdk.CommandResult(returncode, stdout, stderr)


class ProviderTestCase(unittest.TestCase):
    provider = ""

    def setUp(self) -> None:
        self.module = load(self.provider) if self.provider else None
        self.home_dirs: list[Any] = []

    def tearDown(self) -> None:
        for directory in self.home_dirs:
            directory.cleanup()

    def context(
        self,
        *,
        config: Mapping[str, Any] | None = None,
        settings: Mapping[str, Any] | None = None,
        routes: Mapping[str, Any] | None = None,
        commands: Mapping[str, Any] | None = None,
        env: Mapping[str, str] | None = None,
        files: Mapping[str, Any] | None = None,
        programs: Sequence[str] = (),
        alive_pids: Sequence[int] | set[int] | None = None,
        process_cmdlines: Mapping[int, bytes | None] | None = None,
        browser_cookie: str | None = None,
        now: datetime = FIXED_NOW,
    ) -> Any:
        """A Context with fakes. `files` are written under a temporary home:
        {".config/foo/auth.json": {...}} — dicts become JSON."""
        import tempfile

        directory = tempfile.TemporaryDirectory()
        self.home_dirs.append(directory)
        home = Path(directory.name)
        for relative, content in (files or {}).items():
            target = home / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, (dict, list)):
                content = json.dumps(content)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")
        self.transport = FakeTransport(routes or {})
        self.runner = FakeRunner(commands or {})
        available = set(programs) | {key.split(" ", 1)[0] for key in (commands or {})}
        alive = set(alive_pids) if alive_pids is not None else None
        cmdlines = dict(process_cmdlines) if process_cmdlines is not None else None
        return sdk.Context(
            self.provider,
            config or {},
            settings=settings or {},
            transport=self.transport,
            loopback_transport_fn=self.transport,
            runner=self.runner,
            env=dict(env or {}),
            home=home,
            which=lambda name: f"/usr/bin/{name}" if name in available else None,
            process_alive=(lambda pid: pid in alive) if alive is not None else sdk.default_process_alive,
            process_cmdline=(lambda pid: cmdlines.get(pid)) if cmdlines is not None else sdk.default_process_cmdline,
            cookie_reader=(lambda domains, required: browser_cookie),
            now=lambda: now,
        )

    def fetch(self, ctx: Any) -> Any:
        return self.module.fetch(ctx)

    def normalized(self, ctx: Any) -> dict[str, Any]:
        """The record after the helper's own normalization, as QML gets it."""
        helper = _helper()
        return helper.normalize(self.fetch(ctx), helper.provider_spec(self.module))

    # -- assertions ---------------------------------------------------------

    def assertSpec(self) -> None:
        spec = self.module.SPEC
        for key in ("id", "name", "shortName", "symbol", "url", "defaultDetail", "auth", "setup", "source", "values", "icon"):
            self.assertIn(key, spec, f"SPEC lacks {key}")
        self.assertIn(spec["auth"], {"api", "oauth", "cli", "local", "web"})
        if spec["icon"] is not None:
            for key in ("from", "license", "mark", "owner"):
                self.assertIn(key, spec["icon"], f"SPEC icon lacks {key}")
        else:
            self.assertEqual(spec["symbol"], "codex-generic-symbolic.svg")
        self.assertEqual(spec["id"], self.provider)
        self.assertTrue((ROOT / "package/contents/icons" / spec["symbol"]).is_file(), "SPEC symbol is not bundled")
        self.assertTrue(spec["url"].startswith("https://"))

    def window(self, record: Mapping[str, Any], label: str) -> dict[str, Any]:
        for item in record.get("windows", []):
            if item["label"] == label:
                return item
        self.fail(f"no window labelled {label!r} in {[w['label'] for w in record.get('windows', [])]}")

    def assertNoSecrets(self, record: Any, *secrets: str) -> None:
        text = json.dumps(record)
        for secret in secrets:
            self.assertNotIn(secret, text, "a credential leaked into the record")


_HELPER = None


def _helper() -> Any:
    global _HELPER
    if _HELPER is None:
        from importlib.machinery import SourceFileLoader

        path = ROOT / "package/contents/tools/limit-widget-helper"
        loader = SourceFileLoader("limit_widget_helper_for_tests", str(path))
        spec = importlib.util.spec_from_loader("limit_widget_helper_for_tests", loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        _HELPER = module
    return _HELPER
