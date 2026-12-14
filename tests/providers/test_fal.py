#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BILLING = "GET https://api.fal.ai/v1/account/billing"


class FalTest(ProviderTestCase):
    provider = "fal"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_balance(self):
        ctx = self.context(config={"apiKey": "fal-secret"}, routes={BILLING: fixture("fal/billing.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 42.5, "currency": "USD"}])
        self.assertEqual(self.transport.requests[0]["url"], "https://api.fal.ai/v1/account/billing?expand=credits")
        self.assertEqual(self.transport.header(0, "Authorization"), "Key fal-secret")
        self.assertNoSecrets(record, "fal-secret", "example-team")

    def test_other_currency_and_bad_code(self):
        ctx = self.context(env={"FAL_KEY": "env"}, routes={BILLING: {"credits": {"current_balance": 7, "currency": "EUR"}}})
        self.assertEqual(self.fetch(ctx)["balances"][0]["currency"], "EUR")
        ctx = self.context(env={"FAL_KEY": "env"}, routes={BILLING: {"credits": {"current_balance": 7, "currency": "eur"}}})
        self.assertEqual(self.fetch(ctx)["balances"][0]["currency"], "USD")

    def test_missing_credits_is_not_zero(self):
        ctx = self.context(config={"apiKey": "k"}, routes={BILLING: {"username": "example-team"}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertNotIn("balances", record)
        ctx = self.context(config={"apiKey": "k"}, routes={BILLING: {"credits": {"current_balance": None}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key_and_missing_permission(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BILLING: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "k"}, routes={BILLING: (403, {})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "forbidden")
        self.assertIn("billing:usage:read", record["detail"])


if __name__ == "__main__":
    unittest.main()
