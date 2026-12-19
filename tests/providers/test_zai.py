#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

GLOBAL = "GET https://api.z.ai/api/monitor/usage/quota/limit"
CN = "GET https://open.bigmodel.cn/api/monitor/usage/quota/limit"
BALANCE = "GET https://www.bigmodel.cn/api/biz/account/query-customer-account-report"


class ZaiTest(ProviderTestCase):
    provider = "zai"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_bigmodel_aliases_only_count_for_the_china_region(self):
        self.assertIsNone(self.fetch(self.context(env={"ZHIPU_API_KEY": "k"})))

    def test_global_session_weekly_and_mcp_windows(self):
        ctx = self.context(config={"apiKey": "zai-secret"}, routes={GLOBAL: fixture("zai/quota.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "MCP"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 25)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T15:00:00+00:00")
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 9)
        self.assertAlmostEqual(self.window(record, "MCP")["usedPercentage"], 22.4)
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual(record["balances"], [])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer zai-secret")
        self.assertNoSecrets(record, "zai-secret")

    def test_implausible_five_hour_reset_is_dropped(self):
        payload = fixture("zai/quota.json")
        payload["data"]["limits"][1]["nextResetTime"] = 1796162400000  # ten hours away
        record = self.normalized(self.context(config={"apiKey": "k"}, routes={GLOBAL: payload}))
        self.assertIsNone(self.window(record, "5h")["resetAt"])

    def test_bigmodel_cn_credit_plan_with_balance(self):
        ctx = self.context(
            config={"region": "bigmodel-cn"},
            files={".config/bigmodel/api_key": "glm-file-key\n"},
            routes={CN: fixture("zai/credit_quota.json"), BALANCE: fixture("zai/balance.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 5)
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 40.0, "currency": "CNY"}])
        self.assertEqual(record["detail"], "lite · more quota on the dashboard")
        self.assertEqual(record["url"], "https://bigmodel.cn/coding-plan/personal/usage")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer glm-file-key")

    def test_cn_balance_failure_keeps_the_quota(self):
        ctx = self.context(
            config={"apiKey": "k", "region": "cn"},
            routes={CN: fixture("zai/quota.json"), BALANCE: (500, "")},
        )
        record = self.normalized(ctx)
        self.assertEqual(len(record["windows"]), 3)
        self.assertEqual(record["balances"], [])

    def test_prepaid_only_cn_account_shows_the_balance(self):
        ctx = self.context(
            env={"BIGMODEL_API_KEY": "k"}, config={"region": "bigmodel-cn"},
            routes={CN: fixture("zai/no_coding_plan.json"), BALANCE: fixture("zai/balance.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 40.0)

    def test_team_scope_sends_selectors(self):
        ctx = self.context(
            config={"apiKey": "k", "region": "bigmodel-cn", "usageScope": "team",
                    "organizationId": "org_1", "projectId": "proj_2"},
            routes={CN: fixture("zai/quota.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["url"], "https://bigmodel.cn/coding-plan/team/usage-stats")
        self.assertTrue(self.transport.requests[0]["url"].endswith("?type=2"))
        self.assertEqual(self.transport.header(0, "Bigmodel-Project"), "proj_2")
        self.assertEqual(len(self.transport.requests), 1)

    def test_team_scope_without_selectors_is_an_error(self):
        ctx = self.context(config={"apiKey": "k", "usageScope": "team"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_unrecognised_limits_never_invent_usage(self):
        payload = {"code": 200, "success": True, "data": {"planName": "Pro", "limits": [{"type": "FUTURE", "unit": 3, "number": 5, "percentage": 40}]}}
        record = self.normalized(self.context(config={"apiKey": "k"}, routes={GLOBAL: payload}))
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])

    def test_api_error_envelope(self):
        payload = {"code": 1001, "success": False, "msg": "token expired"}
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={GLOBAL: payload}))
        self.assertEqual(record["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={GLOBAL: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
