#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

KEY = "GET https://api.trustedrouter.com/v1/key"


class TrustedRouterTest(ProviderTestCase):
    provider = "trustedrouter"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_key_limit(self):
        ctx = self.context(config={"apiKey": "tr-secret"}, routes={KEY: fixture("trustedrouter/key.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        key = self.window(record, "Limit")
        self.assertEqual((key["remaining"], key["limit"], key["used"], key["currency"]), (37.5, 50.0, 12.5, "USD"))
        self.assertIsNone(key["resetAt"])
        self.assertEqual(record["detail"], "$12.50 this month")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer tr-secret")
        self.assertNoSecrets(record, "tr-secret")

    def test_unlimited_key_shows_spend_only(self):
        key = fixture("trustedrouter/key.json")
        key["data"].update(limit_microdollars=None, limit_remaining_microdollars=None)
        ctx = self.context(env={"TRUSTEDROUTER_API_KEY": "k"}, routes={KEY: key})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$12.50 this month")

    def test_malformed_amount_is_an_error(self):
        key = fixture("trustedrouter/key.json")
        key["data"]["limit_remaining_microdollars"] = 1.5
        ctx = self.context(config={"apiKey": "k"}, routes={KEY: key})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        key_null = fixture("trustedrouter/key.json")
        key_null["data"]["usage_monthly_microdollars"] = None
        ctx = self.context(config={"apiKey": "k"}, routes={KEY: key_null})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={KEY: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
