#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.deepseek.com/user/balance"
SUMMARY = "GET https://platform.deepseek.com/api/v0/users/get_user_summary"


class DeepSeekTest(ProviderTestCase):
    provider = "deepseek"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_balance_prefers_funded_usd(self):
        ctx = self.context(config={"apiKey": "sk-ds-secret"}, routes={BALANCE: fixture("deepseek/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 42.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "Paid $40.00 · Granted $2.50")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-ds-secret")
        self.assertNoSecrets(record, "sk-ds-secret")

    def test_funded_cny_is_not_hidden_behind_empty_usd(self):
        payload = fixture("deepseek/balance.json")
        payload["balance_infos"][0]["total_balance"] = "88.00"
        payload["balance_infos"][0]["topped_up_balance"] = "88.00"
        payload["balance_infos"][1]["total_balance"] = "0.00"
        ctx = self.context(env={"DEEPSEEK_KEY": "sk-env"}, routes={BALANCE: payload})
        record = self.fetch(ctx)
        self.assertEqual(record["balances"][0]["amount"], 88.0)
        self.assertEqual(record["balances"][0]["currency"], "CNY")
        self.assertEqual(record["detail"], "Paid ¥88.00 · Granted ¥0.00")

    def test_unavailable_balance(self):
        payload = fixture("deepseek/balance.json")
        payload["is_available"] = False
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: payload})
        self.assertEqual(self.fetch(ctx)["detail"], "Balance unavailable for API calls")

    def test_non_numeric_balance_is_an_error(self):
        payload = fixture("deepseek/balance.json")
        payload["balance_infos"][1]["total_balance"] = "n/a"
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_platform_token_fallback_sums_wallets(self):
        ctx = self.context(
            env={"DEEPSEEK_PLATFORM_TOKEN": "user-token"},
            routes={SUMMARY: fixture("deepseek/user_summary.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"][0]["amount"], 8.0)
        self.assertEqual(record["detail"], "Paid $7.25 · Granted $0.75")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer user-token")

    def test_expired_platform_session(self):
        ctx = self.context(config={"platformToken": "old"}, routes={SUMMARY: {"code": 40003, "msg": "expired"}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_api_key_wins_over_platform_token(self):
        ctx = self.context(
            config={"apiKey": "k", "platformToken": "t"},
            routes={BALANCE: fixture("deepseek/balance.json")},
        )
        self.fetch(ctx)
        self.assertEqual([r["url"] for r in self.transport.requests], ["https://api.deepseek.com/user/balance"])


if __name__ == "__main__":
    unittest.main()
