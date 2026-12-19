#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.aixy-gateway.com/v1/usage"


class AixyTest(ProviderTestCase):
    provider = "aixy"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_applicable_budgets(self):
        ctx = self.context(config={"apiKey": "aixy-secret"}, routes={USAGE: fixture("aixy/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        # Hard budgets first, the most used first; the unavailable org budget has no window.
        self.assertEqual([w["label"] for w in record["windows"]], ["Key 1d", "Project Month", "User 7d"])
        key = self.window(record, "Key 1d")
        self.assertEqual((key["used"], key["limit"], key["currency"]), (4.5, 10, "USD"))
        project = self.window(record, "Project Month")
        self.assertEqual((project["used"], project["remaining"]), (30, 70))
        self.assertTrue(project["resetAt"].startswith("2027-01-01"))
        self.assertEqual(self.window(record, "User 7d")["used"], 40)
        self.assertEqual(record["detail"], "$1.25 last 7 days")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer aixy-secret")
        self.assertNoSecrets(record, "aixy-secret", "Fixture key", "Fixture project")

    def test_self_hosted_gateway_and_budget_for_another_key(self):
        usage = fixture("aixy/usage.json")
        for budget in usage["budgets"]:
            budget["applies_to"][0]["api_key_id"] = "another-key"
        ctx = self.context(env={"AIXY_API_KEY": "k", "AIXY_BASE_URL": "http://aixy.local:8080/v1"},
                           routes={"GET http://aixy.local:8080/v1/usage": usage})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$1.25 last 7 days")

    def test_unsupported_contract(self):
        ctx = self.context(config={"apiKey": "k"}, routes={USAGE: {"object": "other"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={USAGE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_budgets_and_unhashable_scope_do_not_crash(self):
        ctx = self.context(config={"apiKey": "k"}, routes={
            USAGE: {"object": "key.usage", "currency": "USD", "key": {"id": "k1"}, "budgets": 123},
        })
        self.assertEqual(self.fetch(ctx)["state"], "error")
        ctx = self.context(config={"apiKey": "k"}, routes={
            USAGE: {"object": "key.usage", "currency": "USD", "key": {"id": "k1"},
                    "usage": {"window": "7d", "spend_usd": 1.25},
                    "budgets": [{"scope": {}, "interval": [], "limit_usd": 10, "applies_to": [{"api_key_id": "k1"}]}]},
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
