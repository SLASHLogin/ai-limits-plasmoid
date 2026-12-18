#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.xkiro.com/v1/usage"


class XKiroTest(ProviderTestCase):
    provider = "xkiro"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_daily_free_tokens_and_wallet(self):
        ctx = self.context(config={"apiKey": "xk-secret"}, routes={USAGE: fixture("xkiro/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        daily = self.window(record, "1d")
        self.assertEqual((daily["used"], daily["remaining"], daily["limit"], daily["unit"]), (124035, 4875965, 5000000, "count"))
        self.assertTrue(daily["resetAt"].startswith("2026-12-02T00:00"))
        self.assertEqual(record["balances"], [{"id": "wallet", "label": "Wallet", "amount": 4.8123, "currency": "USD"}])
        self.assertEqual(record["detail"], "Pay as you go")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer xk-secret")
        self.assertNoSecrets(record, "xk-secret", "someone@example.invalid")

    def test_uncapped_allowance_has_no_window(self):
        usage = {"object": "usage", "plan": "Pro", "free_tokens": {"used_today": 0, "limit_per_day": None, "remaining": None}}
        ctx = self.context(env={"XKIRO_API_KEY": "k"}, routes={USAGE: usage})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Pro · no daily cap reported")

    def test_malformed_counter(self):
        ctx = self.context(config={"apiKey": "k"}, routes={USAGE: {"object": "usage", "free_tokens": {"used_today": -1}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={USAGE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
