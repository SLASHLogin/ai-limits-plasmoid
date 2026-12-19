#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.linkup.so/v1/credits/balance"


class LinkupTest(ProviderTestCase):
    provider = "linkup"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_balance(self):
        ctx = self.context(config={"apiKey": "lk-secret"}, routes={BALANCE: fixture("linkup/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 13.75, "currency": "USD"}])
        self.assertEqual(record["windows"], [])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer lk-secret")
        self.assertNoSecrets(record, "lk-secret")

    def test_zero_balance_from_environment(self):
        ctx = self.context(env={"LINKUP_API_KEY": "env"}, routes={BALANCE: {"balance": 0}})
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], 0)

    def test_malformed_balance_is_an_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: {"balance": "13.75"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
