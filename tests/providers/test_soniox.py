#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.soniox.com/v1/organization/balance"
MONTHLY = "GET https://api.soniox.com/v1/organization/usage/monthly"


class SonioxTest(ProviderTestCase):
    provider = "soniox"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_budget_and_prepaid_balance(self):
        ctx = self.context(
            config={"apiKey": "soniox-secret"},
            routes={BALANCE: fixture("soniox/balance.json"), MONTHLY: fixture("soniox/monthly.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (12.5, 50.0, "USD"))
        self.assertTrue(month["resetAt"].startswith("2027-01-01T00:00:00"))
        self.assertEqual(record["balances"], [{"id": "prepaid", "label": "Prepaid", "amount": 42.75, "currency": "USD"}])
        self.assertEqual(record["detail"], "$12.50 this month")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer soniox-secret")
        self.assertNoSecrets(record, "soniox-secret")

    def test_invoice_billing_and_zero_budget(self):
        ctx = self.context(
            env={"SONIOX_ORG_API_KEY": "env"},
            routes={BALANCE: {"available_balance_usd": "0", "invoice_billing_enabled": True},
                    MONTHLY: {"month": "2026-12", "usage_usd": "3.10", "monthly_budget_usd": "0"}},
        )
        record = self.fetch(ctx)
        # Neither a zero budget nor an invoice account's zero balance is shown as a quota.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [])
        self.assertEqual(record["detail"], "$3.10 this month")

    def test_invalid_amounts(self):
        ctx = self.context(config={"apiKey": "k"}, routes={
            BALANCE: fixture("soniox/balance.json"), MONTHLY: {"month": "2026-12", "usage_usd": 12.5}})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        for bad_month in ("0000-01", "9999-12"):
            ctx = self.context(config={"apiKey": "k"}, routes={
                BALANCE: fixture("soniox/balance.json"),
                MONTHLY: {"month": bad_month, "usage_usd": "1.00", "monthly_budget_usd": "10.00"},
            })
            self.assertEqual(self.fetch(ctx)["state"], "error", bad_month)
        ctx = self.context(config={"apiKey": "k"}, routes={
            BALANCE: fixture("soniox/balance.json"),
            MONTHLY: {"month": "2026-12", "usage_usd": "9" * 400, "monthly_budget_usd": "10.00"},
        })
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_and_project_keys(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={BALANCE: (401, {})}))["state"],
                         "unauthenticated")
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={BALANCE: (403, {})}))["state"],
                         "forbidden")


if __name__ == "__main__":
    unittest.main()
