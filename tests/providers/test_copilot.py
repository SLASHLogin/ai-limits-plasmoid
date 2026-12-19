#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the GitHub Copilot provider module."""

from __future__ import annotations

import unittest

from testkit import ProviderTestCase, fixture


class CopilotTest(ProviderTestCase):
    provider = "copilot"

    def test_spec(self):
        self.assertSpec()

    def test_payload_becomes_a_counted_window(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (0, fixture("copilot/user.json"))})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        win = record["windows"][0]
        self.assertEqual(win["remaining"], 217)
        self.assertEqual(win["limit"], 300)
        self.assertEqual(win["unit"], "count")
        self.assertEqual(win["label"], "Premium")
        self.assertEqual(win["period"], "month")

    def test_unlimited_is_not_converted_to_a_total(self):
        payload = fixture("copilot/user.json")
        payload["quota_snapshots"]["premium_interactions"] = {"unlimited": True}
        ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertIn("unlimited", record["detail"])

    def test_missing_gh_is_unauthenticated(self):
        ctx = self.context()
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_gh_failure_is_unauthenticated(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (1, "", "not logged in")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_invalid_json_is_error(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (0, "not-json")})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
