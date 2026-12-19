#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

ME = "GET https://sofya.co/v1/auth/me"


class SofyaTest(ProviderTestCase):
    provider = "sofya"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_pools(self):
        ctx = self.context(config={"apiKey": "sofya-secret"}, routes={ME: fixture("sofya/me.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        amounts = {item["label"]: item["amount"] for item in record["balances"]}
        self.assertEqual(amounts, {"Credits": 1034, "Plan": 997, "Purchased": 37})
        self.assertEqual(record["detail"], "Free tier")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sofya-secret")
        self.assertNoSecrets(record, "sofya-secret", "fixture-response-key", "fixture@example.invalid")

    def test_pay_as_you_go_with_only_available_credits(self):
        body = {"credits": 0, "is_free_tier": False}
        record = self.fetch(self.context(env={"SOFYA_API_KEY": "env"}, routes={ME: body}))
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 0, "unit": "credits"}])
        self.assertEqual(record["detail"], "Pay as you go")

    def test_malformed_balance(self):
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={ME: {"credits": -1}}))
        self.assertEqual(record["state"], "error")

    def test_rejected_key(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={ME: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
