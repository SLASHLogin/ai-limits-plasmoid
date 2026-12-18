#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

QUOTAS = "GET https://api.synthetic.new/v2/quotas"


class SyntheticTest(ProviderTestCase):
    provider = "synthetic"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_plan_weekly_ignores_retired_subscription(self):
        ctx = self.context(config={"apiKey": "syn-secret"}, routes={QUOTAS: fixture("synthetic/plan_weekly.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["7d", "Search 1h"])
        weekly = self.window(record, "7d")
        # planWeeklyLimit is in percentage points even below 1%.
        self.assertAlmostEqual(weekly["usedPercentage"], 99.5)
        self.assertEqual(weekly["resetAt"], "2026-12-03T08:00:00+00:00")
        search = self.window(record, "Search 1h")
        self.assertAlmostEqual(search["usedPercentage"], 8.0)
        self.assertEqual(search["resetAt"], "2026-12-01T12:15:05.743000+00:00")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer syn-secret")
        self.assertNoSecrets(record, "syn-secret")

    def test_legacy_lanes_under_data_with_fractions_and_credits(self):
        ctx = self.context(env={"SYNTHETIC_API_KEY": "env"}, routes={QUOTAS: fixture("synthetic/legacy.json")})
        record = self.fetch(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Search 1h"])
        self.assertAlmostEqual(self.window(record, "5h")["used_percentage"], 25.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2025-12-01T14:00:00+00:00")
        self.assertAlmostEqual(self.window(record, "7d")["used_percentage"], 2.0)
        self.assertAlmostEqual(self.window(record, "Search 1h")["used_percentage"], 0.8)
        self.assertEqual(record["detail"], "$0.72 of $36.00 credits")

    def test_generic_quota_list(self):
        ctx = self.context(config={"apiKey": "k"}, routes={QUOTAS: fixture("synthetic/generic.json")})
        record = self.fetch(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Monthly", "1d"])
        self.assertEqual(self.window(record, "Monthly")["used_percentage"], 25.0)
        self.assertEqual(self.window(record, "Monthly")["resetAt"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(self.window(record, "1d")["used_percentage"], 75.0)
        self.assertEqual(record["detail"], "Starter")

    def test_response_without_quotas_is_an_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes={QUOTAS: {"plan": "Starter"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={QUOTAS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
