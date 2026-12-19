#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.meshy.ai/openapi/v2/balance"


class MeshyTest(ProviderTestCase):
    provider = "meshy"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_balance(self):
        ctx = self.context(config={"apiKey": "msy-secret"}, routes={BALANCE: fixture("meshy/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 1840, "unit": "credits"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer msy-secret")
        self.assertNoSecrets(record, "msy-secret")

    def test_zero_from_environment(self):
        record = self.fetch(self.context(env={"MESHY_API_KEY": "env"}, routes={BALANCE: {"balance": 0}}))
        self.assertEqual(record["balances"][0]["amount"], 0)

    def test_invalid_balance_is_not_zero(self):
        for body in ({}, {"balance": None}, {"balance": 1.5}, {"balance": -1}, {"balance": "10"}):
            record = self.fetch(self.context(config={"apiKey": "k"}, routes={BALANCE: body}))
            self.assertEqual(record["state"], "error", body)

    def test_rejected_key(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={BALANCE: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
