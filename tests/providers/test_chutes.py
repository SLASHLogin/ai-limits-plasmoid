#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "https://api.chutes.ai/users/me"
SUBSCRIPTION = f"GET {BASE}/subscription_usage"
QUOTAS = f"GET {BASE}/quotas"


class ChutesTest(ProviderTestCase):
    provider = "chutes"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_rolling_and_monthly_from_subscription_usage(self):
        ctx = self.context(config={"apiKey": "cpk_secret"}, routes={SUBSCRIPTION: fixture("chutes/subscription_usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["4h", "Month"])
        rolling = self.window(record, "4h")
        self.assertEqual((rolling["used"], rolling["limit"]), (40, 100))
        self.assertEqual(rolling["resetAt"], "2026-12-01T14:00:00+00:00")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"]), (250, 1000))
        self.assertEqual(month["resetAt"], "2026-12-31T00:00:00+00:00")
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cpk_secret")
        self.assertNoSecrets(record, "cpk_secret")

    def test_free_account_falls_back_to_chute_quotas(self):
        ctx = self.context(
            env={"CHUTES_API_KEY": "cpk_env"},
            routes={
                SUBSCRIPTION: fixture("chutes/subscription_free.json"),
                QUOTAS: fixture("chutes/quotas.json"),
                f"GET {BASE}/quota_usage/0": fixture("chutes/quota_usage.json"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(len(record["windows"]), 1)
        quota = record["windows"][0]
        self.assertEqual((quota["label"], quota["used"], quota["limit"]), ("Quota", 10, 100))
        self.assertEqual(record["detail"], "No active subscription")
        self.assertEqual([r["url"].rsplit("/me/", 1)[1] for r in self.transport.requests],
                         ["subscription_usage", "quotas", "quota_usage/0"])

    def test_partial_subscription_fills_rolling_from_quotas(self):
        subscription = fixture("chutes/subscription_usage.json")
        del subscription["rolling_window"]
        ctx = self.context(
            config={"apiKey": "k", "baseUrl": "https://chutes.example.test"},
            routes={
                "GET https://chutes.example.test/users/me/subscription_usage": subscription,
                "GET https://chutes.example.test/users/me/quotas": {
                    "rolling_window": {"requests": 40, "limit": 100, "window_minutes": 240, "unit": "requests"}},
            },
        )
        record = self.fetch(ctx)
        self.assertEqual([(w["label"], w["used"]) for w in record["windows"]], [("4h", 40), ("Month", 250)])

    def test_quota_failure_does_not_hide_subscription(self):
        subscription = fixture("chutes/subscription_usage.json")
        del subscription["rolling_window"]
        ctx = self.context(config={"apiKey": "k"}, routes={SUBSCRIPTION: subscription, QUOTAS: (500, "")})
        record = self.fetch(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Month"])

    def test_rejected_key_even_on_optional_request(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={SUBSCRIPTION: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(
            config={"apiKey": "bad"},
            routes={SUBSCRIPTION: fixture("chutes/subscription_free.json"), QUOTAS: (403, {})},
        )
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_http_base_url_is_refused(self):
        ctx = self.context(config={"apiKey": "k"}, env={"CHUTES_API_URL": "http://chutes.example.test"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_percent_fields(self):
        payload = {"rolling": {"percentUsed": 0.25, "resetAt": 1796126400}, "monthly": {"remainingPercent": 90}}
        ctx = self.context(config={"apiKey": "k"}, routes={SUBSCRIPTION: payload})
        record = self.fetch(ctx)
        self.assertEqual(self.window(record, "4h")["used_percentage"], 25.0)
        self.assertEqual(self.window(record, "4h")["resetAt"], "2026-12-01T12:00:00+00:00")
        self.assertEqual(self.window(record, "Month")["used_percentage"], 10.0)

    def test_skips_dot_segment_chute_id_and_infinite_duration(self):
        ctx = self.context(
            config={"apiKey": "k"},
            routes={
                SUBSCRIPTION: {"rolling": {"percentUsed": 0.25, "windowDays": 1e308}},
                QUOTAS: {"quotas": [{"id": ".."}, {"id": "."}]},
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(len(self.transport.requests), 2)


if __name__ == "__main__":
    unittest.main()
