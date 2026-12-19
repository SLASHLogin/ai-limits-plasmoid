#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

GRAPHQL = "POST https://app.warp.dev/graphql/v2?op=GetRequestLimitInfo"


class WarpTest(ProviderTestCase):
    provider = "warp"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_monthly_and_addon_credits(self):
        ctx = self.context(config={"apiKey": "wk-secret"}, routes={GRAPHQL: fixture("warp/limits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits", "Add-on"])
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["remaining"], credits["limit"]), (375, 1125, 1500))
        self.assertTrue(credits["resetAt"].startswith("2026-12-28T19:16:33"))
        addon = self.window(record, "Add-on")
        self.assertEqual((addon["remaining"], addon["limit"]), (15, 35))
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer wk-secret")
        self.assertEqual(self.transport.header(0, "User-Agent"), "Warp/1.0")
        body = json.loads(self.transport.requests[0]["body"])
        self.assertEqual(body["operationName"], "GetRequestLimitInfo")
        self.assertNoSecrets(record, "wk-secret")

    def test_environment_token_and_unlimited_plan(self):
        ctx = self.context(env={"WARP_TOKEN": "wk-env"}, routes={GRAPHQL: fixture("warp/unlimited.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Unlimited credits")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={GRAPHQL: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_graphql_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes={GRAPHQL: {"errors": [{"message": "Something\nbroke"}]}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertEqual(record["detail"], "Warp API error: Something broke")

    def test_missing_usage_fields_do_not_invent_zero(self):
        payload = {"data": {"user": {"user": {
            "requestLimitInfo": {"isUnlimited": False, "requestLimit": 1500},
            "bonusGrants": [{"requestCreditsGranted": 50}],
        }}}}
        ctx = self.context(config={"apiKey": "k"}, routes={GRAPHQL: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
