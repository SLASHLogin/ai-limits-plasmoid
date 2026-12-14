#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

POINTS = "GET https://apps.abacus.ai/api/_getOrganizationComputePoints"
BILLING = "POST https://apps.abacus.ai/api/_getBillingInfo"


class AbacusTest(ProviderTestCase):
    provider = "abacus"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_monthly_credits_with_billing(self):
        ctx = self.context(
            config={"cookie": "sessionid=cookie-secret"},
            routes={POINTS: fixture("abacus/compute-points.json"), BILLING: fixture("abacus/billing.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (5249.5, 20000))
        self.assertTrue(credits["resetAt"].startswith("2026-12-15T08:00"))
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual(self.transport.header(0, "Cookie"), "sessionid=cookie-secret")
        self.assertNoSecrets(record, "cookie-secret")

    def test_billing_failure_keeps_credits(self):
        ctx = self.context(
            settings={"browserCookies": {"enabled": True}},
            browser_cookie="sessionid=browser",
            routes={POINTS: fixture("abacus/compute-points.json"), BILLING: (500, "")},
        )
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertIsNone(credits["resetAt"])
        self.assertNotEqual(record.get("detail"), "Pro")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "sessionid=old"}, routes={POINTS: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_session_error_in_envelope(self):
        ctx = self.context(config={"cookie": "sessionid=old"},
                           routes={POINTS: {"success": False, "error": "Session expired, please login"}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
