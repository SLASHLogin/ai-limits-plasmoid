#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BILLING = "GET https://console.sakana.ai/billing"
PAYG = "GET https://console.sakana.ai/billing?tab=payAsYouGo"


class SakanaTest(ProviderTestCase):
    provider = "sakana"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_quotas_plan_and_prepaid_balance(self):
        ctx = self.context(
            config={"cookie": "sb-session=cookie-secret"},
            routes={BILLING: fixture("sakana/billing.html"), PAYG: fixture("sakana/payg.html")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        session = self.window(record, "5h")
        self.assertEqual(session["usedPercentage"], 42.5)
        self.assertTrue(session["resetAt"].startswith("2026-12-01T15:30"))
        week = self.window(record, "7d")
        self.assertEqual(week["usedPercentage"], 18)
        self.assertTrue(week["resetAt"].startswith("2026-12-07T00:00"))
        self.assertEqual(record["balances"][0]["amount"], 1234.56)
        self.assertEqual(record["balances"][0]["currency"], "USD")
        self.assertEqual(record["detail"], "Standard $20/mo")
        self.assertEqual(self.transport.header(0, "Cookie"), "sb-session=cookie-secret")
        self.assertNoSecrets(record, "cookie-secret")

    def test_environment_cookie_and_missing_payg(self):
        ctx = self.context(
            env={"SAKANA_COOKIE": "sb-session=env"},
            routes={BILLING: fixture("sakana/billing.html"), PAYG: (500, "")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [])

    def test_login_page_means_signed_out(self):
        ctx = self.context(config={"cookie": "sb-session=old"}, routes={BILLING: fixture("sakana/login.html")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "sb-session=old"}, routes={BILLING: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_percentage(self):
        html = fixture("sakana/billing.html").replace("42.5% used", "142.5% used")
        ctx = self.context(config={"cookie": "sb-session=x"}, routes={BILLING: html})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
