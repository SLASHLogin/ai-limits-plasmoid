#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://admin-api.exa.ai/team-management/api-keys/key-fixture-0001/usage"
SETUP = {"apiKey": "exa-service-secret", "apiKeyId": "key-fixture-0001"}


class ExaTest(ProviderTestCase):
    provider = "exa"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"apiKeyId": "key-fixture-0001"})))

    def test_month_to_date_key_spend(self):
        ctx = self.context(config=SETUP, routes={USAGE: fixture("exa/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$3.42 this month")
        url = self.transport.requests[0]["url"]
        self.assertIn("start_date=2026-12-01T00%3A00%3A00.000Z", url)
        self.assertIn("end_date=2026-12-01T12%3A00%3A00.000Z", url)
        self.assertEqual(self.transport.header(0, "x-api-key"), "exa-service-secret")
        self.assertNoSecrets(record, "exa-service-secret")

    def test_environment_and_zero_spend(self):
        usage = fixture("exa/usage.json")
        usage["total_cost_usd"] = 0
        ctx = self.context(env={"EXA_SERVICE_KEY": "env", "EXA_API_KEY_ID": "key-fixture-0001"}, routes={USAGE: usage})
        self.assertEqual(self.fetch(ctx)["detail"], "$0.00 this month")

    def test_missing_key_id_and_mismatched_period(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}))["state"], "error")
        usage = fixture("exa/usage.json")
        usage["period"]["start"] = "2026-11-01T00:00:00.000Z"
        record = self.fetch(self.context(config=SETUP, routes={USAGE: usage}))
        self.assertEqual(record["state"], "error")

    def test_rejected_and_unpermitted_keys(self):
        self.assertEqual(self.fetch(self.context(config=SETUP, routes={USAGE: (401, {})}))["state"], "unauthenticated")
        self.assertEqual(self.fetch(self.context(config=SETUP, routes={USAGE: (403, {})}))["state"], "forbidden")


if __name__ == "__main__":
    unittest.main()
