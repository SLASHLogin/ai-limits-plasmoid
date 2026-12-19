#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from datetime import datetime

from testkit import ProviderTestCase, fixture

STATUS = "auggie account status"
CREDITS = "GET https://app.augmentcode.com/api/credits"
SUBSCRIPTION = "GET https://app.augmentcode.com/api/subscription"


class AugmentTest(ProviderTestCase):
    provider = "augment"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "unrelated=1"})))

    def test_cli_current_layout(self):
        ctx = self.context(commands={STATUS: fixture("augment/account-status.txt")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (130946, 450000, 319054))
        reset = datetime.fromisoformat(credits["resetAt"])
        self.assertEqual((reset.year, reset.month), (2026, 12))
        self.assertIn(reset.day, (9, 10))
        self.assertEqual(record["detail"], "450,000 credits/month")

    def test_cli_legacy_layout(self):
        ctx = self.context(commands={STATUS: fixture("augment/account-status-legacy.txt")})
        credits = self.window(self.normalized(ctx), "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (953170, 964827, 11657))

    def test_signed_out_cli_falls_back_to_cookie(self):
        ctx = self.context(commands={STATUS: "Not signed in. Run `auggie login` first."},
                           config={"cookie": "_session=aug-cookie; other=1"},
                           routes={CREDITS: fixture("augment/credits.json"),
                                   SUBSCRIPTION: fixture("augment/subscription.json")})
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (37500, 50000))
        self.assertTrue(credits["resetAt"].startswith("2026-12-20"))
        self.assertEqual(record["detail"], "Developer")
        self.assertEqual(self.transport.header(0, "Cookie"), "_session=aug-cookie; other=1")
        self.assertNoSecrets(record, "aug-cookie", "someone@example.invalid", "Example Org")
        ctx = self.context(commands={STATUS: "Authentication failed"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_limit_from_remaining_plus_consumed(self):
        ctx = self.context(config={"cookie": "session=s"},
                           routes={CREDITS: {"usageUnitsRemaining": 40, "usageUnitsConsumedThisBillingCycle": 60},
                                   SUBSCRIPTION: (500, "")})
        credits = self.window(self.normalized(ctx), "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (60, 100))

    def test_expired_session(self):
        ctx = self.context(config={"cookie": "session=old"}, routes={CREDITS: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
