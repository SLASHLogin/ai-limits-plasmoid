#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://openapi.tripo3d.ai/v3/account/balance"


class TripoTest(ProviderTestCase):
    provider = "tripo"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_available_and_reserved_credits(self):
        ctx = self.context(config={"apiKey": "tsk_secret"}, routes={BALANCE: fixture("tripo/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        # The reservation is not subtracted from the available balance again.
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 1250, "unit": "credits"}])
        self.assertEqual(record["detail"], "30 reserved")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer tsk_secret")
        self.assertNoSecrets(record, "tsk_secret")

    def test_zero_credits_from_environment(self):
        ctx = self.context(env={"TRIPO_API_KEY": "env"}, routes={BALANCE: {"code": 0, "data": {"balance": 0, "frozen": 0}}})
        record = self.fetch(ctx)
        self.assertEqual(record["balances"][0]["amount"], 0)
        self.assertNotIn("detail", record)

    def test_error_code_and_malformed_amounts(self):
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: {"code": 2001, "message": "nope"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: {"code": 0, "data": {"balance": -1, "frozen": 0}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
