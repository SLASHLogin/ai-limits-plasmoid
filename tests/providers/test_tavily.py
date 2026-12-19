#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.tavily.com/usage"


class TavilyTest(ProviderTestCase):
    provider = "tavily"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_plan_and_key_credits(self):
        ctx = self.context(config={"apiKey": "tvly-secret"}, routes={USAGE: fixture("tavily/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        plan = self.window(record, "Plan")
        self.assertEqual((plan["used"], plan["limit"], plan["remaining"]), (500, 1000, 500))
        key = self.window(record, "Key")
        self.assertEqual((key["used"], key["limit"]), (150, 200))
        self.assertEqual(record["detail"], "Bootstrap · Pay-go 25 / 100 credits")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer tvly-secret")
        self.assertNoSecrets(record, "tvly-secret")

    def test_unlimited_key_has_no_window(self):
        payload = fixture("tavily/usage.json")
        payload["key"]["limit"] = None
        del payload["account"]["paygo_usage"], payload["account"]["paygo_limit"]
        ctx = self.context(env={"TAVILY_API_KEY": "env"}, routes={USAGE: payload})
        record = self.fetch(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Plan"])
        self.assertEqual(record["detail"], "Bootstrap")

    def test_malformed_usage_is_an_error(self):
        payload = fixture("tavily/usage.json")
        payload["account"]["plan_usage"] = -1
        ctx = self.context(config={"apiKey": "k"}, routes={USAGE: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key_and_rate_limit(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={USAGE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "k"}, routes={USAGE: (429, {})})
        self.assertEqual(self.fetch(ctx)["state"], "rateLimited")


if __name__ == "__main__":
    unittest.main()
