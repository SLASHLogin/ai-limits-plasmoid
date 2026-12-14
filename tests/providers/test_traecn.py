#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

TOKEN = "POST https://api.trae.cn/cloudide/api/v3/common/GetUserToken"
USAGE = "POST https://api.trae.cn/trae/api/v2/pay/user_current_entitlement_list"


class TraeCNTest(ProviderTestCase):
    provider = "traecn"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_summary_and_plan(self):
        ctx = self.context(
            config={"cookie": "sessionid=trae-secret"},
            routes={TOKEN: fixture("traecn/token.json"), USAGE: fixture("traecn/entitlements.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (2000, 10000, 8000))
        self.assertIsNone(credits["resetAt"])
        self.assertEqual(record["detail"], "Fixture Pro")
        self.assertEqual(self.transport.header(1, "Authorization"), "Cloud-IDE-JWT jwt-fixture-token")
        self.assertEqual(json.loads(self.transport.requests[1]["body"]), {"require_usage": True, "full_data": True})
        self.assertNoSecrets(record, "trae-secret", "jwt-fixture-token")

    def test_fractional_and_zero_allowances(self):
        payload = {"is_credits_billing": True, "usage_summary": {"total_amount": 16400, "consumed_amount": 5677.34}}
        ctx = self.context(config={"cookie": "s=1"}, routes={TOKEN: fixture("traecn/token.json"), USAGE: payload})
        self.assertEqual(self.window(self.normalized(ctx), "Credits")["used"], 5677.34)
        zero = {"is_credits_billing": True, "usage_summary": {"total_amount": 0, "consumed_amount": 0}}
        ctx = self.context(config={"cookie": "s=1"}, routes={TOKEN: fixture("traecn/token.json"), USAGE: zero})
        self.assertEqual(self.normalized(ctx)["windows"], [])

    def test_non_credit_billing_fails_closed(self):
        payload = {"is_credits_billing": False, "usage_summary": {"total_amount": 100, "consumed_amount": 1}}
        ctx = self.context(config={"cookie": "s=1"}, routes={TOKEN: fixture("traecn/token.json"), USAGE: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_signed_out_code(self):
        ctx = self.context(config={"cookie": "s=1"}, routes={TOKEN: fixture("traecn/token.json"), USAGE: {"code": 1001}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "s=1"}, routes={TOKEN: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
