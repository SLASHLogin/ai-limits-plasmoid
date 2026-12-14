#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "https://sub2api.example.test"
USAGE = f"GET {BASE}/v1/usage"


class Sub2APITest(ProviderTestCase):
    provider = "sub2api"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"baseUrl": BASE})))

    def test_private_network_http_is_refused(self):
        # sub2api allows plain HTTP for loopback only.
        record = self.fetch(self.context(config={"apiKey": "k", "baseUrl": "http://192.168.1.4:8080"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_quota_key_with_rate_limits(self):
        ctx = self.context(env={"SUB2API_API_KEY": "sk-sub-secret", "SUB2API_BASE_URL": BASE},
                           routes={USAGE: fixture("sub2api/quota.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Quota"])
        five = self.window(record, "5h")
        self.assertEqual((five["used"], five["limit"], five["currency"]), (5, 20, "USD"))
        self.assertTrue(five["resetAt"].startswith("2026-12-01T14:30"))
        quota = self.window(record, "Quota")
        self.assertEqual((quota["remaining"], quota["limit"]), (75, 100))
        self.assertEqual(record["detail"], "$1.25 today")
        self.assertIn("days=30&timezone=UTC", self.transport.requests[0]["url"])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-sub-secret")
        self.assertNoSecrets(record, "sk-sub-secret")

    def test_subscription_group_and_wallet_on_loopback(self):
        ctx = self.context(config={"apiKey": "k", "baseUrl": "http://127.0.0.1:8080/v1/usage"},
                           routes={"GET http://127.0.0.1:8080/v1/usage": fixture("sub2api/subscription.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["1d", "7d", "Month"])
        self.assertEqual(self.window(record, "Month")["remaining"], 2520)
        self.assertEqual(record["balances"][0]["amount"], 8.5)
        self.assertEqual(record["balances"][0]["currency"], "USD")
        self.assertEqual(record["detail"], "Fixture Group")

    def test_invalid_key_flag(self):
        ctx = self.context(config={"apiKey": "k", "baseUrl": BASE}, routes={USAGE: {"isValid": False}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad", "baseUrl": BASE}, routes={USAGE: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
