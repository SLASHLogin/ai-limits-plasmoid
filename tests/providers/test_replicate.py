#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

PAGE = "GET https://replicate.com/account/billing"
BASE = "https://replicate.com/api/organizations/example-org"
INVOICES = f"GET {BASE}/invoices"
CREDIT = f"GET {BASE}/unused-credit"
COOKIE = "sessionid=session-secret; csrftoken=csrf"


class ReplicateTest(ProviderTestCase):
    provider = "replicate"

    def routes(self, **overrides):
        routes = {
            PAGE: (200, fixture("replicate/billing.html"), {"Content-Type": "text/html"}),
            INVOICES: fixture("replicate/invoices.json"),
            CREDIT: fixture("replicate/unused-credit.json"),
        }
        routes.update(overrides)
        return routes

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))
        # A header without the session cookie is not a session.
        self.assertIsNone(self.fetch(self.context(config={"cookie": "csrftoken=x"})))

    def test_monthly_spend_and_credit(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [{"id": "credit", "label": "Credits", "amount": 7.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "$12.34 this month")
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "session-secret")

    def test_browser_cookie_and_credit_failure_keep_spend(self):
        ctx = self.context(
            settings={"browserCookies": {"enabled": True}},
            browser_cookie="sessionid=from-browser",
            routes=self.routes(**{CREDIT: (500, "")}),
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "$12.34 this month")

    def test_signed_out_page_is_an_expired_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={PAGE: fixture("replicate/signed-out.html")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={PAGE: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_cost_is_an_error_not_zero(self):
        invoices = fixture("replicate/invoices.json")
        del invoices["invoices"][0]["total_cost_before_adjustments"]
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{INVOICES: invoices}))
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejects_dot_segment_username_from_billing_page(self):
        for bad in ("..", ".", "a/b", "a\\\\b"):
            html = f'<script id="react-component-props" type="application/json">{{"account":{{"kind":"user","username":"{bad}"}}}}</script>'
            ctx = self.context(config={"cookie": COOKIE}, routes={PAGE: html})
            self.assertEqual(self.fetch(ctx)["state"], "error", bad)
            self.assertEqual(len(self.transport.requests), 1, bad)


if __name__ == "__main__":
    unittest.main()
