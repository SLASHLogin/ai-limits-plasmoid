#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

SUMMARY = "POST https://www.workbuddy.cn/billing/meter/get-user-resource-summary"
PAID = "POST https://www.workbuddy.cn/billing/meter/get-user-resource-paid-packages"
FREE = "POST https://www.workbuddy.cn/billing/meter/get-user-resource-free-packages"
EMPTY = {"code": 0, "msg": "OK", "data": {"Accounts": [], "TotalCount": 0}}
CHROME_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{}.0.0.0 Safari/537.36"


class WorkBuddyTest(ProviderTestCase):
    provider = "workbuddy"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_free_tier_credits_with_free_cycle_reset(self):
        ctx = self.context(
            config={"cookie": "session=wb-secret", "userAgent": "Mozilla/5.0 Fixture"},
            routes={SUMMARY: fixture("workbuddy/summary.json"), PAID: EMPTY, FREE: fixture("workbuddy/free_packages.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["remaining"], credits["limit"], credits["used"]), (450, 500, 50))
        # 2026-12-31 23:59:59 CST plus one second.
        self.assertEqual(credits["resetAt"], "2026-12-31T16:00:00+00:00")
        self.assertEqual(record["detail"], "体验版")
        self.assertEqual(self.transport.header(0, "User-Agent"), "Mozilla/5.0 Fixture")
        self.assertNoSecrets(record, "wb-secret")

    def test_paid_cycle_rewards_and_reserved(self):
        ctx = self.context(
            config={"cookie": "session=x"},
            routes={SUMMARY: fixture("workbuddy/summary_rewards.json"), PAID: fixture("workbuddy/paid_packages.json"),
                    FREE: fixture("workbuddy/free_packages.json")},
        )
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertEqual((credits["remaining"], credits["limit"]), (4100.09, 6139))
        self.assertEqual(credits["resetAt"], "2026-12-24T04:44:14+00:00")
        rewards = self.window(record, "Rewards")
        self.assertEqual((rewards["remaining"], rewards["limit"]), (621, 2139))
        self.assertIsNone(rewards["resetAt"])
        self.assertEqual(record["detail"], "专业版 · 12 reserved · rewards lapse 10 Dec")

    def test_chrome_user_agent_retries_previous_major(self):
        ctx = self.context(
            config={"cookie": "session=x"},
            commands={"google-chrome --version": "Google Chrome 143.0.7499.40\n"},
            routes={SUMMARY: (401, ""), PAID: EMPTY, FREE: EMPTY},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.header(0, "User-Agent"), CHROME_UA.format(143))
        self.assertEqual(self.transport.header(1, "User-Agent"), CHROME_UA.format(142))

    def test_failed_listings_keep_the_balance(self):
        ctx = self.context(
            config={"cookie": "session=x", "userAgent": "UA"},
            routes={SUMMARY: fixture("workbuddy/summary.json"), PAID: (500, ""), FREE: (401, "")},
        )
        record = self.normalized(ctx)
        self.assertIsNone(self.window(record, "Credits")["resetAt"])

    def test_api_error_code(self):
        ctx = self.context(config={"cookie": "s=1", "userAgent": "UA"}, routes={SUMMARY: {"code": 10001, "data": {}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "s=1", "userAgent": "UA"}, routes={SUMMARY: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
