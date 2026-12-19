#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

ME = "GET https://console.x.com/api/me"
CREDITS = "GET https://console.x.com/api/accounts/1234567890/credits"
COOKIE = "auth_token=auth-secret; ct0=csrf-secret; lang=en"


class XAPITest(ProviderTestCase):
    provider = "xapi"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_purchased_plus_free_balance(self):
        ctx = self.context(config={"cookie": COOKIE},
                           routes={ME: fixture("xapi/me.json"), CREDITS: fixture("xapi/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Balance", "amount": 47.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "$5.00 free")
        self.assertEqual(self.transport.header(0, "X-CSRF-Token"), "csrf-secret")
        self.assertNoSecrets(record, "auth-secret", "csrf-secret")

    def test_negative_balance_kept(self):
        ctx = self.context(config={"cookie": COOKIE},
                           routes={ME: fixture("xapi/me.json"), CREDITS: {"credits": {"balance": -3.25}}})
        record = self.normalized(ctx)
        self.assertEqual(record["balances"][0]["amount"], -3.25)

    def test_cookie_without_ct0(self):
        ctx = self.context(config={"cookie": "auth_token=a"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_expired_session_code_215(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={ME: (400, fixture("xapi/expired.json"))})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rate_limited(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={ME: (429, "")})
        self.assertEqual(self.fetch(ctx)["state"], "rateLimited")


if __name__ == "__main__":
    unittest.main()
