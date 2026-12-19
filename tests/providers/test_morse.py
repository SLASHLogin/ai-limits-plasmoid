#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

KEY = "GET https://inference.trymorse.ai/v1/key"


class MorseTest(ProviderTestCase):
    provider = "morse"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_limited_key_reads_its_monthly_limit(self):
        ctx = self.context(config={"apiKey": "morse-secret"}, routes={KEY: fixture("morse/limited.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["remaining"], month["limit"], month["currency"]), (1.25, 3.75, 5, "USD"))
        self.assertTrue(month["resetAt"].startswith("2027-01-01T00:00:00"))
        self.assertEqual(record["balances"], [])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer morse-secret")
        self.assertNoSecrets(record, "morse-secret")

    def test_never_resetting_limit_has_no_reset(self):
        body = fixture("morse/limited.json")
        body["spend_limit"].update(reset="never", resets_at=None)
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={KEY: body}))
        self.assertIsNone(self.window(record, "Key")["resetAt"])

    def test_unlimited_key_reads_the_account_balance(self):
        ctx = self.context(env={"MORSE_API_KEY": "env"}, routes={KEY: fixture("morse/unlimited.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 1.234567, "currency": "USD"}])

    def test_fractional_micros_fail(self):
        body = fixture("morse/limited.json")
        body["spend_limit"]["spent_micros"] = 12.5
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={KEY: body}))["state"], "error")

    def test_neither_balance_nor_limit_fails(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={KEY: {"spend_limit": None}}))["state"], "error")

    def test_rejected_key(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={KEY: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
