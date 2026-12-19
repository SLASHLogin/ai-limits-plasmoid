#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Collector integration tests: snapshot precedence, CodexBar interop, and the network guard.

Per-provider vendor response parsing tests live in tests/providers/test_<id>.py.
"""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = Path(os.environ.get(
    "LIMIT_WIDGET_HELPER", ROOT / "package/contents/tools/limit-widget-helper"))
PROVIDER_MODULES = ROOT / "package/contents/tools/providers"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_helper():
    """Import the collector as a module so its functions can be called."""
    loader = importlib.machinery.SourceFileLoader("limit_widget_helper", str(HELPER))
    spec = importlib.util.spec_from_loader("limit_widget_helper", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class SnapshotPrecedenceTest(unittest.TestCase):
    """A saved limits.json snapshot is the credential-free fallback.

    A live sign-in always wins over it; the snapshot is read only when no
    live credential exists, never to shadow one with frozen values.
    """

    MODULE_TEMPLATE = (
        "SPEC = {'id': 'demo', 'name': 'Demo', 'url': 'https://example.com', 'alwaysShow': True}\n"
        "def fetch(ctx):\n"
        "    state = ctx.env.get('DEMO_STATE', 'unauthenticated')\n"
        "    if state == 'live':\n"
        "        return {'state': 'ok', 'windows': [{'id': 'api', 'label': 'API', 'unit': 'count', "
        "'remaining': 25.5, 'limit': 25.5, 'used': 0.0}]}\n"
        "    return {'state': state, 'detail': 'stubbed'}\n"
    )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.config_home = base / "config"
        (self.config_home / "limit-widget").mkdir(parents=True)
        self.modules = base / "providers"
        self.modules.mkdir()
        for name in ("__init__.py", "_sdk.py", "_cookies.py"):
            (self.modules / name).symlink_to(PROVIDER_MODULES / name)
        (self.modules / "demo.py").write_text(self.MODULE_TEMPLATE, encoding="utf-8")

    def write_limits(self, payload):
        (self.config_home / "limit-widget" / "limits.json").write_text(
            json.dumps(payload), encoding="utf-8")

    def demo_provider(self, state):
        keep = ("PATH", "PYTHONPATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")
        env = {name: os.environ[name] for name in keep if name in os.environ}
        env.update({
            "HOME": self.temp.name,
            "XDG_CONFIG_HOME": str(self.config_home),
            "LIMIT_WIDGET_PROVIDERS_DIR": str(self.modules),
            "LIMIT_WIDGET_CODEXBAR": str(Path(self.temp.name) / "no-codexbar"),
            "DEMO_STATE": state,
        })
        completed = subprocess.run(
            [sys.executable, str(HELPER), "--json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        snapshot = json.loads(completed.stdout)
        return next(p for p in snapshot["providers"] if p["id"] == "demo")

    def test_live_source_wins_over_a_saved_snapshot(self):
        self.write_limits({"providers": {"demo": {"remaining": 1, "limit": 2}}})

        provider = self.demo_provider("live")
        self.assertEqual(provider["state"], "ok")
        self.assertEqual(provider["remaining"], 25.5)
        self.assertEqual(provider["limit"], 25.5)

    def test_saved_snapshot_is_used_when_no_live_sign_in_exists(self):
        self.write_limits({"providers": {"demo": {"remaining": 17.25, "limit": 27}}})

        provider = self.demo_provider("unauthenticated")
        self.assertEqual(provider["remaining"], 17.25)
        self.assertEqual(provider["limit"], 27)

    def test_live_error_does_not_fall_back_to_a_stale_snapshot(self):
        self.write_limits({"providers": {"demo": {"remaining": 17.25, "limit": 27}}})

        provider = self.demo_provider("error")
        self.assertEqual(provider["state"], "error")
        self.assertIsNone(provider["remaining"])


class CodexBarInteropTest(unittest.TestCase):
    """CodexBar is optional: absent it changes nothing, present it adds rows."""

    def setUp(self):
        self.helper = load_helper()

    def stub_cli(self, payload, returncode=0):
        h = self.helper
        h.shutil_which = lambda name: "/usr/bin/codexbar" if name == "codexbar" else None
        patcher = mock.patch.object(
            h.subprocess,
            "run",
            side_effect=lambda *a, **k: subprocess.CompletedProcess(
                a[0] if a else [], returncode, json.dumps(payload), ""
            ),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_absent_cli_adds_nothing(self):
        h = self.helper
        h.shutil_which = lambda name: None
        self.assertEqual(h.codexbar_extra_providers(set()), [])

    def test_only_providers_without_a_native_collector_are_added(self):
        """The native collectors need no binary, so they must keep their own rows."""
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        ids = [r["id"] for r in rows]
        self.assertNotIn("codexbar:codex", ids)
        self.assertIn("codexbar:cursor", ids)

    def test_window_minutes_become_this_widget_s_labels(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("5h", labels)
        self.assertIn("7d", labels)
        # 40% used must be reported as 60 remaining.
        self.assertAlmostEqual(labels["5h"]["remaining"], 60.0)

    def test_extra_rate_window_keeps_its_own_title(self):
        """A tighter per-feature cap must not hide behind a looser window."""
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("Fast requests", labels)
        self.assertAlmostEqual(labels["Fast requests"]["remaining"], 15.0)

    def test_provider_with_no_windows_is_skipped(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        self.assertNotIn("codexbar:gemini", [r["id"] for r in rows])

    def test_failing_cli_is_not_an_error_row(self):
        """An unusable CodexBar must degrade to silence, not a broken row."""
        self.stub_cli({}, returncode=1)
        self.assertEqual(self.helper.codexbar_extra_providers(set()), [])


class NoNetworkTest(unittest.TestCase):
    """The guard is only worth having if it actually refuses a connection."""

    def test_outbound_connections_are_blocked(self):
        import socket
        if not hasattr(socket, "create_connection"):
            self.skipTest("no socket module")
        try:
            import sitecustomize
        except ImportError:
            self.skipTest("guard not on PYTHONPATH; run via tests/run-offline.sh")
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 443), timeout=2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
