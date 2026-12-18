#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BILLING = "GET https://api.venice.ai/api/v1/billing/balance"
KEY = "GET https://api.venice.ai/api/v1/api_keys/rate_limits"


class VeniceTest(ProviderTestCase):
    provider = "venice"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_admin_key_reads_allocation_and_usd(self):
        ctx = self.context(config={"apiKey": "vn-secret"}, routes={BILLING: fixture("venice/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        diem = self.window(record, "DIEM")
        self.assertEqual((diem["remaining"], diem["used"], diem["limit"]), (62.5, 37.5, 100))
        self.assertEqual(record["balances"], [{"id": "usd", "label": "USD", "amount": 4.2, "currency": "USD"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer vn-secret")
        self.assertNoSecrets(record, "vn-secret")

    def test_inference_key_falls_back_to_key_balances(self):
        ctx = self.context(
            env={"VENICE_KEY": "inference"},
            routes={BILLING: (401, {"error": "Admin API key required"}), KEY: fixture("venice/rate_limits.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0], {"id": "usd", "label": "USD", "amount": 12.5, "currency": "USD"})
        self.assertEqual(record["balances"][1], {"id": "diem", "label": "DIEM", "amount": 0, "unit": "DIEM"})

    def test_blocked_consumption_keeps_balance(self):
        payload = {"canConsume": False, "consumptionCurrency": "USD", "balances": {"usd": -1.5, "diem": None}}
        ctx = self.context(config={"apiKey": "k"}, routes={BILLING: payload})
        record = self.fetch(ctx)
        self.assertEqual(record["balances"], [{"id": "usd", "label": "USD", "amount": -1.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "API calls blocked")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BILLING: (401, {}), KEY: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_balance(self):
        payload = {"canConsume": True, "balances": {"usd": "lots"}}
        ctx = self.context(config={"apiKey": "k"}, routes={BILLING: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
