#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CREDITS = "GET https://www.raycast.com/frontend_api/current_user/ai_credits"
COOKIE = "_ga=tracking; __raycast_session=session-secret; csrf_token=csrf; other=x"


class RaycastTest(ProviderTestCase):
    provider = "raycast"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "csrf_token=x"})))

    def test_credit_allowance(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: fixture("raycast/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["remaining"], credits["limit"], credits["used"]), (337.5, 500, 162.5))
        self.assertTrue(credits["resetAt"].startswith("2026-12-26T00:00:00"))
        self.assertEqual(record["detail"], "Pro+")
        # Only the session and CSRF cookies reach Raycast.
        self.assertEqual(self.transport.header(0, "Cookie"), "__raycast_session=session-secret; csrf_token=csrf")
        self.assertEqual(self.transport.header(0, "Origin"), "https://www.raycast.com")
        self.assertNoSecrets(record, "session-secret")

    def test_zero_allowance_shows_the_balance(self):
        payload = {"remaining_balance_credits": 12, "total_balance_credits": 0}
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 12, "unit": "credits"}])

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_denied_account_is_not_an_expired_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_malformed_amount_is_an_error(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: {"remaining_balance_credits": "lots"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
