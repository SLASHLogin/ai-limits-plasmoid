#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

OVERVIEW = "GET https://console.typesafe.ai/api/billing/overview"
COOKIE = "console_session=session-secret"


class TypeSafeTest(ProviderTestCase):
    provider = "typesafe"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_balance_and_cycle_spend(self):
        ctx = self.context(config={"cookie": "Cookie: " + COOKIE}, routes={OVERVIEW: fixture("typesafe/overview.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 15.8, "currency": "USD"}])
        self.assertEqual(record["detail"], "Pay As You Go · $4.20 spent (Dec 1 – Dec 31)")
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertEqual(self.transport.header(0, "Sec-Fetch-Site"), "same-origin")
        self.assertNotIn("curl", self.transport.header(0, "User-Agent"))
        self.assertNoSecrets(record, "session-secret")

    def test_free_plan_label(self):
        overview = fixture("typesafe/overview.json")
        overview["billing"].update(plan="free_plan", cycleLabel=None)
        ctx = self.context(config={"cookie": COOKIE}, routes={OVERVIEW: overview})
        self.assertEqual(self.fetch(ctx)["detail"], "Free · $4.20 spent")

    def test_login_page_is_an_expired_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={OVERVIEW: fixture("typesafe/login.html")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={OVERVIEW: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_cross_origin_refusal_is_an_integration_error(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={OVERVIEW: (403, "Cross-origin request refused")})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_missing_balance_is_an_error_not_zero(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={OVERVIEW: {"billing": {"spent": 1}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
