#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BILLING = "GET https://api.v0.dev/v1/user/billing"
RATE = "GET https://api.v0.dev/v1/rate-limits"


class V0Test(ProviderTestCase):
    provider = "v0"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_token_billing_rate_limit_and_on_demand(self):
        ctx = self.context(
            config={"apiKey": "v0-secret", "scope": "project-demo"},
            routes={BILLING: fixture("v0/billing-token.json"), RATE: fixture("v0/rate-limits.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        billing = self.window(record, "Billing")
        self.assertEqual((billing["remaining"], billing["limit"]), (750, 1000))
        self.assertNotIn("currency", billing)
        self.assertTrue(billing["resetAt"].startswith("2027-01-15T"))
        rate = self.window(record, "Rate limit")
        self.assertEqual((rate["remaining"], rate["limit"]), (80, 100))
        self.assertEqual(record["balances"], [{"id": "ondemand", "label": "On-demand", "amount": 12.5}])
        self.assertIn("scope=project-demo", self.transport.requests[0]["url"])
        self.assertIn("scope=project-demo", self.transport.requests[1]["url"])
        self.assertNoSecrets(record, "v0-secret")

    def test_legacy_billing_without_remaining(self):
        ctx = self.context(
            env={"V0_API_KEY": "env"},
            routes={BILLING: {"billingType": "legacy", "data": {"limit": 1000}}, RATE: {"limit": 100}},
        )
        record = self.fetch(ctx)
        # Known limits without remaining amounts: no percentage is invented.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Legacy billing")

    def test_malformed_billing(self):
        for body in ({"billingType": "token"}, {"billingType": "unknown", "data": {"remaining": 1, "limit": 2}},
                     {"billingType": "legacy", "data": {"remaining": 1}}):
            ctx = self.context(config={"apiKey": "k"}, routes={BILLING: body, RATE: fixture("v0/rate-limits.json")})
            self.assertEqual(self.fetch(ctx)["state"], "error", body)

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BILLING: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
