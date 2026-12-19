#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

KEY = "GET https://api.llmgateway.io/v1/key"


class DevPassTest(ProviderTestCase):
    provider = "devpass"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_plan_and_premium_week(self):
        ctx = self.context(config={"apiKey": "llmgw-secret"}, routes={KEY: fixture("devpass/key.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Plan", "Premium 7d"])
        plan = self.window(record, "Plan")
        self.assertEqual((plan["used"], plan["limit"], plan["currency"], plan["resetAt"]), (25, 237, "USD", None))
        premium = self.window(record, "Premium 7d")
        self.assertEqual((premium["used"], premium["limit"]), (5.0, 35.55))
        self.assertTrue(premium["resetAt"].startswith("2026-12-04T12:00"))
        self.assertEqual(record["detail"], "DevPass Pro")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer llmgw-secret")
        self.assertNoSecrets(record, "llmgw-secret", "Fixture key")

    def test_pay_as_you_go_key_with_limit(self):
        key = fixture("devpass/key.json")
        key["data"].update(devPlan="none", limit="100")
        ctx = self.context(env={"DEVPASS_API_KEY": "k"}, routes={KEY: key})
        record = self.normalized(ctx)
        limit = self.window(record, "Key")
        self.assertEqual((limit["used"], limit["limit"]), (31.42, 100))
        self.assertEqual(record["detail"], "Pay as you go · $31.42 key spend")

    def test_malformed_amount(self):
        key = fixture("devpass/key.json")
        key["data"]["devPlanCreditsUsed"] = "NaN"
        ctx = self.context(config={"apiKey": "k"}, routes={KEY: key})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={KEY: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
