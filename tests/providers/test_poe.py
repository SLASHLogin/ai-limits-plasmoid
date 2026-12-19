#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.poe.com/usage/current_balance"


class PoeTest(ProviderTestCase):
    provider = "poe"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_point_balance(self):
        ctx = self.context(config={"apiKey": "poe-secret"}, routes={BALANCE: fixture("poe/current_balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "points", "label": "Points", "amount": 1234567, "unit": "points"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer poe-secret")
        self.assertNoSecrets(record, "poe-secret")

    def test_string_balance_from_environment(self):
        ctx = self.context(env={"POE_API_KEY": "env"}, routes={BALANCE: {"current_point_balance": "2500"}})
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], 2500)

    def test_missing_and_malformed_balance(self):
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: {}})
        self.assertEqual(self.fetch(ctx)["state"], "unknown")
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: {"current_point_balance": "lots"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
