#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Usage history: what the collector records and what it projects."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from testkit import _helper

HOUR = 3600
NOW = 1_800_000_000


def provider(share, reset_in=3 * HOUR, minutes=300, state="ok"):
    from datetime import datetime, timezone
    reset = datetime.fromtimestamp(NOW + reset_in, timezone.utc).isoformat()
    return {"id": "demo", "state": state, "windows": [{
        "id": "five_hour", "label": "5h", "remaining": share, "limit": 100,
        "windowMinutes": minutes, "resetAt": reset}]}


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.helper = _helper()
        self.state = tempfile.TemporaryDirectory()
        self.previous = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self.state.name

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self.previous
        self.state.cleanup()

    def record(self, share, at, **kwargs):
        rows = [provider(share, reset_in=NOW + 3 * HOUR - at, **kwargs)]
        self.helper.record_history(rows, now=at)
        return rows[0]["windows"][0]

    def stored(self):
        return json.loads((Path(self.state.name) / "limit-widget/history.json").read_text())

    def test_records_only_shares_and_times(self):
        self.record(90, NOW - HOUR)
        self.assertEqual(self.stored(), {"demo": {"five_hour": [[NOW - HOUR, 90.0]]}})
        self.assertEqual(os.stat(Path(self.state.name) / "limit-widget/history.json").st_mode & 0o777, 0o600)

    def test_history_and_projection(self):
        self.record(90, NOW - 2 * HOUR)
        self.record(80, NOW - HOUR)
        window = self.record(70, NOW)
        self.assertEqual(len(window["history"]), 3)
        # 20 points in 2 hours, 70 left: empty in 7 hours, after the reset.
        self.assertNotIn("runsOutAt", window)
        window = self.record(10, NOW + HOUR // 2)
        # 80 points in 2.5 hours, 10 left: empty in ~19 minutes, before the reset.
        self.assertIn("runsOutAt", window)

    def test_a_refill_restarts_the_rate(self):
        self.record(20, NOW - 2 * HOUR)
        self.record(5, NOW - HOUR)
        self.record(100, NOW - HOUR // 2)
        window = self.record(99, NOW)
        self.assertNotIn("runsOutAt", window)

    def test_unchanged_values_are_not_resampled_too_often(self):
        self.record(90, NOW)
        self.record(90, NOW + 60)
        self.assertEqual(len(self.stored()["demo"]["five_hour"]), 1)
        self.record(90, NOW + 300)
        self.assertEqual(len(self.stored()["demo"]["five_hour"]), 2)

    def test_old_samples_and_failed_rows_age_out(self):
        self.record(90, NOW - 9 * 24 * HOUR)
        self.record(80, NOW, state="error")
        self.assertEqual(self.stored(), {})

    def test_history_is_limited_to_the_current_window(self):
        self.record(50, NOW - 6 * HOUR)
        window = self.record(90, NOW)
        self.assertNotIn("history", window)


if __name__ == "__main__":
    unittest.main()
