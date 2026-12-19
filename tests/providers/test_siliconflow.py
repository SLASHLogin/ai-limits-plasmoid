#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

PAGE = "GET https://cloud.siliconflow.cn/me/expensebill"
WALLET = "GET https://cloud.siliconflow.cn/walletd-server/api/v1/subject/profile/peek"
INTL = "GET https://api.siliconflow.com/v1/user/info"
CN_API = "GET https://api.siliconflow.cn/v1/user/info"
COOKIE = "__SF_auth.session-token=sf-secret"


class SiliconFlowTest(ProviderTestCase):
    provider = "siliconflow"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"region": "international"})))

    def test_china_console_balance_in_cny(self):
        ctx = self.context(
            config={"cookie": COOKIE},
            routes={PAGE: (200, "<html></html>", {"x-subject-id": "subj_123"}), WALLET: fixture("siliconflow/wallet.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 12.5, "currency": "CNY"}])
        self.assertEqual(self.transport.header(1, "x-subject-id"), "subj_123")
        self.assertEqual(self.transport.header(1, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "sf-secret", "subj_123")

    def test_browser_cookie_without_the_session_cookie_is_ignored(self):
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie="other=1")
        self.assertIsNone(self.fetch(ctx))

    def test_console_without_subject_is_a_signed_out_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={PAGE: (200, "<html>login</html>")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_console_rejects_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={PAGE: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_international_api_key_balance_in_usd(self):
        ctx = self.context(
            env={"SILICONFLOW_API_KEY": "sk-sf", "SILICONFLOW_BASE_URL": "https://api.siliconflow.com/v1"},
            routes={INTL: fixture("siliconflow/user_info.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["balances"][0]["amount"], 88.88)
        self.assertEqual(record["balances"][0]["currency"], "USD")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-sf")

    def test_china_key_without_cookie_explains_the_retired_api(self):
        ctx = self.context(config={"apiKey": "sk-cn"}, routes={CN_API: (410, "")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("cookie", record["detail"])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad", "region": "international"}, routes={INTL: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
