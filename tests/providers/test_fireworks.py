#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

ACCOUNTS = "GET https://api.fireworks.ai/v1/accounts"
SUMMARY = "GET https://api.fireworks.ai/v1/accounts/fixture-team/billing/summary"
STALE = "GET https://api.fireworks.ai/v1/accounts/old-team/billing/summary"


class FireworksTest(ProviderTestCase):
    provider = "fireworks"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_discovered_account_spend(self):
        ctx = self.context(
            env={"FIREWORKS_API_KEY": "fw-secret"},
            routes={ACCOUNTS: fixture("fireworks/accounts.json"), SUMMARY: fixture("fireworks/summary.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        # USD line items only: 41.25 + 21.74; the EUR row is skipped.
        self.assertEqual(record["detail"], "$62.99 last 30 days")
        url = self.transport.requests[1]["url"]
        self.assertIn("startTime=2026-11-01T12%3A00%3A00Z", url)
        self.assertIn("endTime=2026-12-01T12%3A00%3A00Z", url)
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer fw-secret")
        self.assertNoSecrets(record, "fw-secret")

    def test_stale_configured_account_is_rediscovered(self):
        ctx = self.context(
            config={"apiKey": "fw", "accountId": "old-team"},
            routes={STALE: (404, {}), ACCOUNTS: fixture("fireworks/accounts.json"),
                    SUMMARY: fixture("fireworks/summary.json")},
        )
        self.assertEqual(self.fetch(ctx)["detail"], "$62.99 last 30 days")

    def test_empty_summary_for_a_listed_account(self):
        ctx = self.context(
            config={"apiKey": "fw", "accountId": "fixture-team"},
            routes={SUMMARY: {"lineItems": []}, ACCOUNTS: fixture("fireworks/accounts.json")},
        )
        self.assertEqual(self.fetch(ctx)["detail"], "No spend in the last 30 days")

    def test_several_accounts_need_a_choice(self):
        accounts = {"accounts": [{"name": "accounts/a"}, {"name": "accounts/b"}]}
        record = self.fetch(self.context(config={"apiKey": "fw"}, routes={ACCOUNTS: accounts}))
        self.assertEqual(record["state"], "error")
        self.assertIn("accountId", record["detail"])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={ACCOUNTS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
