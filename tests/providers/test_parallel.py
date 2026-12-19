#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "POST https://platform.parallel.ai/api/rpc/billing/payments/refresh-balance"
COOKIE = "session=session-secret"


class ParallelTest(ProviderTestCase):
    provider = "parallel"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_balance_and_pending_debit(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: fixture("parallel/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 12.34, "currency": "USD"}])
        self.assertEqual(record["detail"], "$2.50 pending debit")
        request = self.transport.requests[0]
        self.assertEqual(request["body"], b"{}")
        self.assertEqual(self.transport.header(0, "Origin"), "https://platform.parallel.ai")
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "session-secret")

    def test_zero_pending_debit_is_not_shown(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: {"kind": "ok", "data": {"balance": 0, "pendingDebitBalanceCents": 0}}})
        record = self.fetch(ctx)
        self.assertEqual(record["balances"][0]["amount"], 0)
        self.assertNotIn("detail", record)

    def test_signed_out_answers(self):
        for answer in ((401, ""), (403, ""), (200, "<html>Sign in</html>", {"Content-Type": "text/html"})):
            ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: answer})
            self.assertEqual(self.fetch(ctx)["state"], "unauthenticated", answer)

    def test_changed_format_is_an_error_not_zero(self):
        for body in ({"kind": "error"}, {"kind": "ok", "data": {"balance": "12"}}):
            ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: body})
            self.assertEqual(self.fetch(ctx)["state"], "error", body)

    def test_rate_limited(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: (429, "")})
        self.assertEqual(self.fetch(ctx)["state"], "rateLimited")


if __name__ == "__main__":
    unittest.main()
