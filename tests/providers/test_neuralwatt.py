#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

QUOTA = "GET https://api.neuralwatt.com/v1/quota"


class NeuralwattTest(ProviderTestCase):
    provider = "neuralwatt"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_kwh_allowance_key_allowance_and_credits(self):
        ctx = self.context(config={"apiKey": "nw-secret"}, routes={QUOTA: fixture("neuralwatt/quota.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        kwh = self.window(record, "kWh")
        self.assertEqual((kwh["used"], kwh["limit"], kwh["remaining"]), (5.0, 20.0, 15.0))
        self.assertEqual(kwh["resetAt"], "2026-12-15T00:00:00+00:00")
        key = self.window(record, "Key")
        self.assertEqual((key["used"], key["limit"], key["currency"]), (12.5, 50.0, "USD"))
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 32.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "Standard plan · $12.25 this month")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer nw-secret")
        self.assertNoSecrets(record, "nw-secret", "example-key")

    def test_prepaid_only_with_derived_remaining(self):
        payload = {"balance": {"total_credits_usd": 10, "credits_used_usd": 4, "accounting_method": "token"},
                   "subscription": None}
        ctx = self.context(env={"NEURALWATT_API_KEY": "env"}, routes={QUOTA: payload})
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 6)
        self.assertEqual(record["detail"], "Token")

    def test_blocked_key_and_base_url(self):
        payload = fixture("neuralwatt/quota.json")
        payload["key"]["allowance"]["blocked"] = True
        ctx = self.context(
            config={"apiKey": "k", "baseUrl": "https://nw.example.test/v1/"},
            routes={"GET https://nw.example.test/v1/quota": payload},
        )
        self.assertEqual(self.window(self.fetch(ctx), "Key")["used_percentage"], 100.0)

    def test_malformed_quota(self):
        ctx = self.context(config={"apiKey": "k"}, routes={QUOTA: {"balance": {"credits_remaining_usd": "32"}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        ctx = self.context(config={"apiKey": "k"}, routes={QUOTA: {"subscription": {}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={QUOTA: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
