#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Provider status: Statuspage.io and Google Workspace incidents, cached."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from testkit import _helper

STATUSPAGE_MINOR = {
    "page": {"id": "x", "name": "OpenAI", "url": "https://status.openai.com"},
    "status": {"indicator": "minor", "description": "Partially Degraded Service"},
}
WORKSPACE = [
    {"id": "old", "end": "2026-11-01T00:00:00+00:00", "severity": "high",
     "affected_products": [{"id": "npdyhgECDJ6tB66MxXyo"}]},
    {"id": "other", "severity": "high", "affected_products": [{"id": "someone-else"}]},
    {"id": "now", "severity": "medium", "status_impact": "SERVICE_DISRUPTION",
     "affected_products": [{"title": "Gemini", "id": "npdyhgECDJ6tB66MxXyo"}],
     "most_recent_update": {"status": "SERVICE_DISRUPTION",
                            "text": "**Summary**\nGemini responses are delayed for some users.\n"}},
]


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.helper = _helper()
        self.cache = tempfile.TemporaryDirectory()
        self.previous = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = self.cache.name
        self.calls = []

        def fake_http_json(url, headers, method="GET", data=None):
            self.calls.append(url)
            if url.startswith("https://www.google.com/appsstatus"):
                return WORKSPACE, {}, 200, None
            if url == "https://status.openai.com/api/v2/status.json":
                return STATUSPAGE_MINOR, {}, 200, None
            return None, {}, 0, "Network request failed"

        self.original = self.helper.http_json
        self.helper.http_json = fake_http_json

    def tearDown(self):
        self.helper.http_json = self.original
        if self.previous is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self.previous
        self.cache.cleanup()

    def test_statuspage_and_workspace(self):
        rows = [{"id": "codex", "state": "ok"}, {"id": "gemini", "state": "ok"}, {"id": "copilot", "state": "unsupported"}]
        self.helper.attach_status(rows, now=1000)
        self.assertEqual(rows[0]["status"], {"indicator": "minor", "description": "Partially Degraded Service",
                                             "url": "https://status.openai.com"})
        self.assertEqual(rows[1]["status"]["indicator"], "major")
        self.assertEqual(rows[1]["status"]["description"], "Gemini responses are delayed for some users.")
        self.assertNotIn("status", rows[2])

    def test_cached_within_a_few_minutes(self):
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000)
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1100)
        self.assertEqual(len(self.calls), 1)
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000 + 300)
        self.assertEqual(len(self.calls), 2)

    def test_a_failed_check_keeps_the_last_answer(self):
        self.helper.attach_status([{"id": "codex", "state": "ok"}], now=1000)
        self.helper.http_json = lambda *a, **k: (None, {}, 0, "Network request failed")
        rows = [{"id": "codex", "state": "ok"}, {"id": "claude", "state": "ok"}]
        self.helper.attach_status(rows, now=2000)
        self.assertEqual(rows[0]["status"]["indicator"], "minor")
        self.assertNotIn("status", rows[1])

    def test_malformed_incidents_do_not_break_the_collector(self):
        incidents = [{"id": "x", "product": None, "severity": "high", "affected_products": None},
                     {"id": "y", "product": None, "severity": "medium",
                      "affected_products": [{"id": "npdyhgECDJ6tB66MxXyo"}]}]
        self.assertEqual(self.helper.workspace_status(incidents, "npdyhgECDJ6tB66MxXyo")["indicator"], "major")

        def broken(*args, **kwargs):
            raise RuntimeError("unexpected payload")

        self.helper.http_json = broken
        rows = [{"id": "codex", "state": "ok"}]
        self.helper.attach_status(rows, now=5000)
        self.assertNotIn("status", rows[0])

    def test_no_active_incident_reads_none(self):
        self.assertEqual(self.helper.workspace_status(WORKSPACE[:2], "npdyhgECDJ6tB66MxXyo")["indicator"], "none")


if __name__ == "__main__":
    unittest.main()
