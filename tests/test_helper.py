#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = Path(os.environ.get("LIMIT_WIDGET_HELPER", ROOT / "package/contents/tools/limit-widget-helper"))
CLAUDE_BRIDGE = ROOT / "helper/limit-widget-claude-statusline"
PROVIDER_MODULES = ROOT / "package/contents/tools/providers"
# The only variables a test run inherits. Everything else — API keys,
# tokens, CLAUDE_CONFIG_DIR, CODEX_HOME — could reach a real account.
# PYTHONPATH carries run-offline.sh's network guard into the subprocess.
INHERITED = ("PATH", "PYTHONPATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")


def isolated_env(root):
    """An environment for one collector run that can reach no real account,
    status page or module provider, and writes only under root.

    root becomes HOME, with the XDG directories beneath it. The module
    directory holds the SDK alone, so no provider module loads: these tests
    cover the native collectors, and tests/providers/ covers the modules.
    """
    root = Path(root)
    modules = root / "modules"
    modules.mkdir(exist_ok=True)
    for support in PROVIDER_MODULES.glob("_*.py"):  # __init__, _sdk, _cookies
        (modules / support.name).symlink_to(support)
    env = {key: os.environ[key] for key in INHERITED if key in os.environ}
    env.update({
        "HOME": str(root),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "LIMIT_WIDGET_PROVIDERS_DIR": str(modules),
        "LIMIT_WIDGET_NO_STATUS": "1",
        "LIMIT_WIDGET_NO_HISTORY": "1",
    })
    return env


class HelperTest(unittest.TestCase):
    def run_helper(self, config_files=None):
        with tempfile.TemporaryDirectory() as temp:
            config_home = Path(temp) / "config"
            config_dir = config_home / "limit-widget"
            config_dir.mkdir(parents=True)
            for name, payload in (config_files or {}).items():
                (config_dir / name).write_text(json.dumps(payload), encoding="utf-8")

            env = isolated_env(temp)
            env["LIMIT_WIDGET_DISABLE_AUTO"] = "1"
            completed = subprocess.run(
                [str(HELPER), "--json"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            return json.loads(completed.stdout)

    def test_empty_configuration_is_explicitly_unknown(self):
        payload = self.run_helper()
        self.assertEqual(payload["version"], 2)
        self.assertEqual([p["id"] for p in payload["providers"]],
                         ["codex", "claude", "copilot", "mistral"])
        self.assertTrue(all(p["state"] == "unsupported" for p in payload["providers"]))
        self.assertTrue(all(p["remaining"] is None for p in payload["providers"]))

    def test_snapshot_is_normalized_and_used_can_be_derived(self):
        payload = self.run_helper({
            "limits.json": {
                "providers": {
                    "codex": {"used": 25, "limit": 100, "detail": "test window"},
                    "claude": {"remaining": -1, "limit": 100},
                }
            }
        })
        codex, claude, _, _ = payload["providers"]
        self.assertEqual(codex["remaining"], 75)
        self.assertEqual(codex["state"], "ok")
        self.assertIsNone(claude["remaining"])
        self.assertEqual(claude["state"], "unknown")

    def test_command_source_is_opt_in_and_precedes_snapshot(self):
        command = [
            sys.executable,
            "-c",
            'print("{\\"remaining\\": 7, \\"limit\\": 20, \\"detail\\": \\"local command\\"}")',
        ]
        payload = self.run_helper({
            "limits.json": {"codex": {"remaining": 1, "limit": 2}},
            "providers.json": {"providers": {"codex": {"command": command}}},
        })
        codex = payload["providers"][0]
        self.assertEqual(codex["remaining"], 7)
        self.assertEqual(codex["limit"], 20)
        self.assertEqual(codex["detail"], "local command")

    def test_multiple_windows_are_preserved(self):
        payload = self.run_helper({
            "limits.json": {
                "providers": {
                    "claude": {
                        "windows": [
                            {"id": "five_hour", "label": "5h", "remaining": 72, "limit": 100},
                            {"id": "seven_day", "label": "7d", "remaining": 91, "limit": 100},
                        ]
                    }
                }
            }
        })
        claude = payload["providers"][1]
        self.assertEqual([w["label"] for w in claude["windows"]], ["5h", "7d"])
        self.assertEqual(claude["remaining"], 72)

    def test_window_unit_separates_percentages_from_counts(self):
        payload = self.run_helper({
            "limits.json": {
                "providers": {
                    "codex": {"used_percentage": 100, "detail": "percent window"},
                    "claude": {"remaining": 72, "limit": 100},
                    "copilot": {"unit": "count", "remaining": 40, "limit": 100},
                }
            }
        })
        codex, claude, copilot, _ = payload["providers"]
        self.assertEqual(codex["unit"], "percent")
        self.assertEqual(codex["remaining"], 0)
        self.assertEqual(claude["unit"], "percent")
        self.assertEqual(copilot["unit"], "count")

    def test_failed_command_does_not_fall_back_to_old_number(self):
        payload = self.run_helper({
            "limits.json": {"codex": {"remaining": 1, "limit": 2}},
            "providers.json": {"providers": {"codex": {"command": ["definitely-not-a-real-command"]}}},
        })
        codex = payload["providers"][0]
        self.assertEqual(codex["state"], "error")
        self.assertIsNone(codex["remaining"])

    def test_elapsed_claude_window_is_stale_rather_than_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            config_home = home / "config"
            config_dir = config_home / "limit-widget"
            config_dir.mkdir(parents=True)
            cache = {
                "providers": {
                    "claude": {
                        "state": "ok",
                        "fetchedAt": "2020-01-01T00:00:00+00:00",
                        "windows": [
                            {
                                "id": "five_hour",
                                "label": "5h",
                                "remaining": 1,
                                "limit": 100,
                                "used": 99,
                                "usedPercentage": 99,
                                "resetAt": "2020-01-01T00:00:00+00:00",
                            },
                            {
                                "id": "seven_day",
                                "label": "7d",
                                "remaining": 30,
                                "limit": 100,
                                "used": 70,
                                "usedPercentage": 70,
                                "resetAt": "2100-01-01T00:00:00+00:00",
                            },
                        ],
                    }
                }
            }
            (config_dir / "claude-limits.json").write_text(json.dumps(cache), encoding="utf-8")
            # No Claude login is reachable, so the helper must fall back to the
            # cache instead of contacting the usage endpoint.
            env = isolated_env(home)
            env.update({
                "CODEX_HOME": str(home / "codex"),
                "PATH": "",
            })
            completed = subprocess.run(
                [sys.executable, str(HELPER), "--json"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            payload = json.loads(completed.stdout)
            claude = payload["providers"][1]
            # An elapsed reset is not evidence that nothing was consumed since.
            self.assertEqual(claude["state"], "stale")
            windows = claude["windows"]
            self.assertEqual([window["usedPercentage"] for window in windows], [99.0, 70.0])
            self.assertEqual([window["remaining"] for window in windows], [1, 30])
            self.assertIn("old", claude["detail"])

    def test_missing_claude_login_never_reports_a_number(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            config_home = home / "config"
            (config_home / "limit-widget").mkdir(parents=True)
            env = isolated_env(home)
            env.update({
                "CODEX_HOME": str(home / "codex"),
                "PATH": "",
            })
            completed = subprocess.run(
                [sys.executable, str(HELPER), "--json"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            claude = json.loads(completed.stdout)["providers"][1]
            self.assertEqual(claude["state"], "unauthenticated")
            self.assertIsNone(claude["remaining"])
            self.assertEqual(claude["windows"], [])


class ClaudeBridgeTest(unittest.TestCase):
    def test_used_percentage_is_inverted_to_remaining(self):
        with tempfile.TemporaryDirectory() as temp:
            config_home = Path(temp) / "config"
            env = isolated_env(temp)
            payload = {
                "rate_limits": {
                    "five_hour": {"used_percentage": 20, "resets_at": 1782600000},
                    "seven_day": {"used_percentage": 65, "resets_at": 1783000000},
                    "seven_day_opus": {"used_percentage": 90, "resets_at": 1783000000},
                }
            }
            subprocess.run(
                [str(CLAUDE_BRIDGE)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                check=True,
                env=env,
            )
            cached = json.loads((config_home / "limit-widget" / "claude-limits.json").read_text())
            windows = cached["providers"]["claude"]["windows"]
            # A per-model weekly cap is recorded too; it often binds first.
            self.assertEqual([window["id"] for window in windows],
                             ["five_hour", "seven_day", "seven_day_opus"])
            self.assertEqual([window["usedPercentage"] for window in windows], [20, 65, 90])
            self.assertEqual([window["remaining"] for window in windows], [80, 35, 10])


if __name__ == "__main__":
    unittest.main()
