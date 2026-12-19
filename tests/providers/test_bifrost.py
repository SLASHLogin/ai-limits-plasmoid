#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "https://bifrost.example.test"
QUOTA = f"GET {BASE}/api/governance/virtual-keys/quota"


class BifrostTest(ProviderTestCase):
    provider = "bifrost"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"baseUrl": BASE})))

    def test_key_without_base_url_asks_for_it(self):
        record = self.fetch(self.context(env={"BIFROST_API_KEY": "vk-x"}))
        self.assertEqual(record["state"], "error")
        self.assertIn("baseUrl", record["detail"])

    def test_budgets_and_rate_limits(self):
        ctx = self.context(config={"apiKey": "vk-secret", "baseUrl": BASE + "/"}, routes={QUOTA: fixture("bifrost/quota.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        labels = [w["label"] for w in record["windows"]]
        self.assertEqual(labels, ["1h", "Month", "Year", "openai 7d", "Tokens 1d", "Requests 1m"])
        hour = self.window(record, "1h")
        self.assertEqual((hour["used"], hour["limit"], hour["currency"]), (2.5, 10, "USD"))
        self.assertTrue(hour["resetAt"].startswith("2026-12-01T12:30"))
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["resetAt"]), (42.5, 150, None))
        tokens = self.window(record, "Tokens 1d")
        self.assertEqual((tokens["used"], tokens["limit"]), (345678, 1000000))
        self.assertNotIn("currency", tokens)
        self.assertTrue(self.window(record, "Requests 1m")["resetAt"].startswith("2026-12-01T12:00:30"))
        self.assertEqual(self.transport.header(0, "x-bf-vk"), "vk-secret")
        self.assertIsNone(self.transport.header(0, "Authorization"))
        self.assertNoSecrets(record, "vk-secret", "fixture-key", "Fixture team")

    def test_merged_rate_limit_without_components(self):
        quota = {"rate_limit": {"request_max_limit": 100, "request_current_usage": 10, "request_reset_duration": "1h"}}
        ctx = self.context(config={"apiKey": "vk", "baseUrl": "http://10.0.0.5:8080"},
                           routes={"GET http://10.0.0.5:8080/api/governance/virtual-keys/quota": quota})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "Requests 1h")["remaining"], 90)

    def test_unlimited_budget_shows_spend(self):
        ctx = self.context(config={"apiKey": "vk", "baseUrl": BASE},
                           routes={QUOTA: {"budgets": [{"id": "u", "max_limit": 0, "current_usage": 5}]}})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$5.00 spent")

    def test_inactive_key_without_quota(self):
        ctx = self.context(config={"apiKey": "vk", "baseUrl": BASE}, routes={QUOTA: {"is_active": False, "budgets": None}})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "vk", "baseUrl": BASE}, routes={QUOTA: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_usage_and_non_list_fields_do_not_invent_zero_or_crash(self):
        payload = {
            "budgets": [{"id": "b1", "max_limit": 100, "reset_duration": "999999999999h", "last_reset": "2026-01-01T00:00:00Z"}],
            "rate_limits": [{"token_max_limit": 1000}],
            "provider_configs": 123,
            "model_configs": True,
        }
        ctx = self.context(config={"apiKey": "vk-x", "baseUrl": BASE}, routes={QUOTA: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
