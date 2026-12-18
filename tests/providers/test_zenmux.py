#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

DETAIL = "GET https://zenmux.ai/api/v1/management/subscription/detail"
BALANCE = "GET https://zenmux.ai/api/v1/management/payg/balance"


class ZenMuxTest(ProviderTestCase):
    provider = "zenmux"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_rolling_quotas_and_overdue_balance(self):
        ctx = self.context(config={"apiKey": "zm-secret"},
                           routes={DETAIL: fixture("zenmux/subscription.json"), BALANCE: fixture("zenmux/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        five = self.window(record, "5h")
        self.assertAlmostEqual(five["usedPercentage"], 7.15)
        self.assertTrue(five["resetAt"].startswith("2026-12-01T14:35:09"))
        week = self.window(record, "7d")
        self.assertEqual((week["remaining"], week["resetAt"]), (75.0, None))
        self.assertEqual(record["balances"], [{"id": "payg", "label": "PAYG", "amount": -12.34, "currency": "USD"}])
        self.assertEqual(record["detail"], "Ultra plan")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer zm-secret")
        self.assertNoSecrets(record, "zm-secret")

    def test_balance_failure_keeps_quotas(self):
        subscription = fixture("zenmux/subscription.json")
        subscription["data"]["account_status"] = "rate_limited"
        ctx = self.context(env={"ZENMUX_MANAGEMENT_API_KEY": "k"},
                           routes={DETAIL: subscription, BALANCE: (500, "oops")})
        record = self.normalized(ctx)
        self.assertEqual(len(record["windows"]), 2)
        self.assertEqual(record["balances"], [])
        self.assertEqual(record["detail"], "Ultra plan · Rate Limited")

    def test_inference_key_is_rejected(self):
        ctx = self.context(config={"apiKey": "inference"}, routes={DETAIL: (403, {})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("Management API key", record["detail"])


if __name__ == "__main__":
    unittest.main()
