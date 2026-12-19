#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

GLOBAL = "GET https://api.moonshot.ai/v1/users/me/balance"
CHINA = "GET https://api.moonshot.cn/v1/users/me/balance"


class MoonshotTest(ProviderTestCase):
    provider = "moonshot"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_international_balance_in_usd(self):
        ctx = self.context(config={"apiKey": "sk-moon-secret"}, routes={GLOBAL: fixture("moonshot/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 42.5, "currency": "USD"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-moon-secret")
        self.assertNoSecrets(record, "sk-moon-secret")

    def test_china_region_from_environment_bills_in_cny_and_shows_deficit(self):
        payload = fixture("moonshot/balance.json")
        payload["data"].update({"available_balance": -3.0, "cash_balance": -13.0})
        ctx = self.context(env={"MOONSHOT_KEY": "sk-cn", "MOONSHOT_REGION": "china"}, routes={CHINA: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["balances"][0]["amount"], -3.0)
        self.assertEqual(record["balances"][0]["currency"], "CNY")
        self.assertEqual(record["detail"], "¥13.00 in deficit")
        self.assertEqual(record["url"], "https://platform.kimi.com/console/account")

    def test_api_error_code(self):
        payload = fixture("moonshot/balance.json")
        payload.update({"code": 5, "status": False})
        ctx = self.context(config={"apiKey": "k"}, routes={GLOBAL: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={GLOBAL: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
