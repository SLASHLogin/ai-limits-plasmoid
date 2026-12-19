#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CHECKLIST = "GET https://api.deepinfra.com/payment/checklist"
USAGE = "GET https://api.deepinfra.com/payment/usage"


class DeepInfraTest(ProviderTestCase):
    provider = "deepinfra"

    def routes(self, checklist=None, usage=None):
        return {
            CHECKLIST: checklist if checklist is not None else fixture("deepinfra/checklist.json"),
            USAGE: usage if usage is not None else fixture("deepinfra/usage.json"),
        }

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_balance_spend_and_limit(self):
        ctx = self.context(config={"apiKey": "di-secret"}, routes=self.routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 95.81, "currency": "USD"}])
        cycle = self.window(record, "Cycle")
        self.assertEqual((cycle["used"], cycle["limit"], cycle["currency"]), (3.94, 20, "USD"))
        self.assertEqual(record["detail"], "$3.94 this month")
        self.assertEqual(self.transport.requests[0]["url"], "https://api.deepinfra.com/payment/checklist?compute_owed=true")
        self.assertEqual(self.transport.requests[1]["url"], "https://api.deepinfra.com/payment/usage?from=current")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer di-secret")
        self.assertNoSecrets(record, "di-secret")

    def test_owed_and_suspended_without_limit(self):
        checklist = {"stripe_balance": 2.75, "recent": 7, "limit": -1, "suspended": True, "suspend_reason": " Payment review "}
        ctx = self.context(env={"DEEPINFRA_TOKEN": "env"}, routes=self.routes(checklist, {"months": []}))
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], -9.75)
        self.assertEqual(record["detail"], "Suspended: Payment review · $7.00 this month")

    def test_malformed_checklist_is_an_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes=self.routes({"stripe_balance": "5", "recent": 1}))
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_and_forbidden_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={CHECKLIST: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "bad"}, routes={CHECKLIST: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")


if __name__ == "__main__":
    unittest.main()
