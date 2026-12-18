#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "https://proxy.example.test"
STATS = f"GET {BASE}/v1/quota-stats"


class LLMProxyTest(ProviderTestCase):
    provider = "llmproxy"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"baseUrl": BASE})))

    def test_public_http_is_refused(self):
        record = self.fetch(self.context(config={"apiKey": "k", "baseUrl": "http://proxy.example.test"}))
        self.assertEqual(record["state"], "error")

    def test_lowest_quota_group_and_totals(self):
        ctx = self.context(
            env={"LLM_PROXY_API_KEY": "proxy-secret", "LLM_PROXY_BASE_URL": BASE + "/v1"},
            routes={STATS: fixture("llmproxy/quota_stats.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        quota = self.window(record, "Quota")
        self.assertEqual(quota["remaining"], 42.0)
        self.assertTrue(quota["resetAt"].startswith("2026-12-01T18:00"))
        self.assertEqual(record["detail"], "1,600 requests · ~$15.50")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer proxy-secret")
        self.assertNoSecrets(record, "proxy-secret")

    def test_private_http_and_summed_totals(self):
        stats = fixture("llmproxy/quota_stats.json")
        del stats["summary"]
        for provider in stats["providers"].values():
            provider.pop("quota_groups")
        ctx = self.context(config={"apiKey": "k", "baseUrl": "http://192.168.1.10:8000"},
                           routes={"GET http://192.168.1.10:8000/v1/quota-stats": stats})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "160 requests · ~$15.50")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad", "baseUrl": BASE}, routes={STATS: (401, "no")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
