#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Status-page checks: Statuspage.io, Google Workspace, caching, and failure isolation."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from testkit import _helper, sdk

STATUSPAGE_MINOR = {
    "status": {"indicator": "minor", "description": "Partially Degraded Service"},
}
WORKSPACE = [
    {"id": "resolved", "end": "2026-01-01T00:00:00Z", "severity": "high",
     "affected_products": [{"id": "npdyhgECDJ6tB66MxXyo"}]},
    {"id": "other", "severity": "high", "affected_products": [{"id": "someone-else"}]},
    {"id": "active", "severity": "medium", "status_impact": "SERVICE_DISRUPTION",
     "affected_products": [{"id": "npdyhgECDJ6tB66MxXyo"}],
     "most_recent_update": {
         "status": "SERVICE_DISRUPTION",
         "text": "**Summary**\nGemini responses are delayed for some users.\nMore detail",
     }},
]


def _response(payload, status=200, error=None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    return sdk.Response(status=status, body=body, error=error)


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.helper = _helper()
        self.cache = tempfile.TemporaryDirectory()
        self.previous = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = self.cache.name
        self.calls: list[str] = []

        def fake_transport(method, url, headers, body, timeout):
            self.calls.append(url)
            if url.startswith("https://www.google.com/appsstatus"):
                return _response(WORKSPACE)
            if url == "https://status.openai.com/api/v2/status.json":
                return _response(STATUSPAGE_MINOR)
            return _response(None, status=0, error="Network request failed")

        self.transport = fake_transport

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self.previous
        self.cache.cleanup()

    def test_statuspage_and_workspace(self):
        rows = [
            {"id": "codex", "state": "ok"},
            {"id": "gemini", "state": "ok"},
            {"id": "copilot", "state": "unsupported"},
        ]
        self.helper.attach_status(rows, now=1000, transport=self.transport)
        self.assertEqual(rows[0]["status"], {
            "indicator": "minor",
            "description": "Partially Degraded Service",
            "url": "https://status.openai.com",
        })
        self.assertEqual(rows[1]["status"]["indicator"], "major")
        self.assertEqual(rows[1]["status"]["description"], "Gemini responses are delayed for some users.")
        self.assertNotIn("status", rows[2])

    def test_shared_feeds_are_fetched_once_per_refresh(self):
        rows = [
            {"id": "codex", "state": "ok"},
            {"id": "openai", "state": "ok"},
            {"id": "gemini", "state": "ok"},
            {"id": "antigravity", "state": "ok"},
        ]
        self.helper.attach_status(rows, now=1000, transport=self.transport)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(rows[0]["status"]["indicator"], "minor")
        self.assertEqual(rows[1]["status"]["indicator"], "minor")
        self.assertEqual(rows[2]["status"]["indicator"], "major")
        self.assertEqual(rows[3]["status"]["indicator"], "major")

    def test_cached_within_a_few_minutes(self):
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000, transport=self.transport)
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1100, transport=self.transport)
        self.assertEqual(len(self.calls), 1)
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000 + 300, transport=self.transport)
        self.assertEqual(len(self.calls), 2)

    def test_a_failed_check_keeps_the_last_answer(self):
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000, transport=self.transport)
        failing = lambda *a, **k: _response(None, status=0, error="Network request failed")
        rows = [{"id": "codex", "state": "ok"}, {"id": "claude", "state": "ok"}]
        self.helper.attach_status(rows, now=2000, transport=failing)
        self.assertEqual(rows[0]["status"]["indicator"], "minor")
        self.assertNotIn("status", rows[1])

    def test_malformed_incidents_and_crashing_transport_do_not_break_collector(self):
        incidents = [
            {"id": "x", "product": None, "severity": "high", "affected_products": None},
            {"id": "y", "product": None, "severity": "medium",
             "affected_products": [{"id": "npdyhgECDJ6tB66MxXyo"}]},
        ]
        self.assertEqual(self.helper.workspace_status(incidents, "npdyhgECDJ6tB66MxXyo")["indicator"], "major")

        def broken(*args, **kwargs):
            raise RuntimeError("unexpected transport failure")

        rows = [{"id": "codex", "state": "ok"}]
        self.helper.attach_status(rows, now=5000, transport=broken)
        self.assertNotIn("status", rows[0])

    def test_corrupted_cache_url_and_unhashable_indicator_are_safe(self):
        path = Path(self.cache.name) / "limit-widget" / "status.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "codex": {"indicator": "minor", "description": "Slow", "url": "file:///etc/passwd", "checkedAt": 1000},
            "claude": {"indicator": ["list-not-str"], "description": "Bad", "checkedAt": 1000},
            "copilot": {"indicator": "minor", "description": "Future", "checkedAt": 99999},
        }), encoding="utf-8")
        rows = [
            {"id": "codex", "state": "ok"},
            {"id": "claude", "state": "ok"},
            {"id": "copilot", "state": "ok"},
        ]
        self.helper.attach_status(rows, now=1050, transport=self.transport)
        self.assertEqual(rows[0]["status"]["url"], "")
        self.assertNotIn("status", rows[1])
        # Future clock-skew cache entry was treated as stale and refetched.
        self.assertIn("https://www.githubstatus.com/api/v2/status.json", self.calls)

    def test_cache_file_is_written_private_0600(self):
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000, transport=self.transport)
        path = Path(self.cache.name) / "limit-widget" / "status.json"
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_no_active_incident_reads_none(self):
        self.assertEqual(self.helper.workspace_status(WORKSPACE[:2], "npdyhgECDJ6tB66MxXyo")["indicator"], "none")


if __name__ == "__main__":
    unittest.main()
