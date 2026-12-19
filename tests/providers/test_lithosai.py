#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

ME = "GET https://console.lithosai.cloud/api/me"
BILLING = "GET https://console.lithosai.cloud/api/billing"
SPEND = "GET https://console.lithosai.cloud/api/billing/spend?start=2026-12-01&end=2026-12-01"
COOKIE = "__Host-console_session=session-secret; __Host-console_csrf=csrf-value"


class LithosAITest(ProviderTestCase):
    provider = "lithosai"

    def routes(self, **overrides):
        routes = {ME: fixture("lithosai/me.json"), BILLING: fixture("lithosai/billing.json"), SPEND: fixture("lithosai/spend.json")}
        routes.update(overrides)
        return routes

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_balance_and_month_spend(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 2.57, "currency": "USD"}])
        self.assertEqual(record["detail"], "$1.50 this month")
        self.assertEqual(self.transport.header(0, "X-Console-Csrf"), "csrf-value")
        self.assertIsNone(self.transport.header(0, "X-Organization-Id"))
        self.assertEqual(self.transport.header(1, "X-Organization-Id"), "org_example123")
        self.assertNoSecrets(record, "session-secret", "someone@example.com", "Example Org")

    def test_spend_failure_keeps_the_balance(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{SPEND: {"start": "2026-11-01", "end": "2026-12-01", "days": []}}))
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Spend unavailable")

    def test_negative_balance_and_hold(self):
        billing = {"balanceNanos": -500000000, "hasCard": False, "onHold": True}
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{BILLING: billing, SPEND: (500, "")}))
        record = self.fetch(ctx)
        self.assertEqual(record["balances"][0]["amount"], -0.5)
        self.assertEqual(record["detail"], "Account on hold · Spend unavailable")

    def test_header_without_the_csrf_cookie(self):
        ctx = self.context(config={"cookie": "__Host-console_session=s"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={ME: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_denied_access(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{BILLING: (403, "")}))
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_malformed_balance_is_an_error(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{BILLING: {"balanceNanos": "12"}}))
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
