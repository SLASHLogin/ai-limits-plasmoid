#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.aerostack.dev/api/billing/usage"


class AerostackTest(ProviderTestCase):
    provider = "aerostack"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_token(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_monthly_tokens(self):
        ctx = self.context(config={"apiKey": "jwt-secret"}, routes={USAGE: fixture("aerostack/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["remaining"]), (150000, 1000000, 850000))
        self.assertIsNone(month["resetAt"])
        self.assertEqual(record["detail"], "Starter")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer jwt-secret")
        self.assertNoSecrets(record, "jwt-secret")

    def test_usage_above_allowance_and_env_token(self):
        body = {"tier": "free", "usage": {"ai_tokens": {"used": 600000, "limit": 450000}}}
        record = self.fetch(self.context(env={"AEROSTACK_TOKEN": "jwt-env"}, routes={USAGE: body}))
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["remaining"]), (600000, 0))

    def test_without_allowance_spend_goes_to_detail(self):
        body = {"usage": {"ai_tokens": {"used": 1200}}}
        record = self.fetch(self.context(config={"apiKey": "jwt"}, routes={USAGE: body}))
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "1,200 tokens this month")

    def test_malformed_counter(self):
        for bad in ("lots", float("inf"), float("nan")):
            body = {"usage": {"ai_tokens": {"used": bad, "limit": 10}}}
            self.assertEqual(self.fetch(self.context(config={"apiKey": "jwt"}, routes={USAGE: body}))["state"], "error")

    def test_expired_jwt(self):
        ctx = self.context(config={"apiKey": "old"}, routes={USAGE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
