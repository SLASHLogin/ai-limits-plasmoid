#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from urllib.parse import parse_qs

from testkit import ProviderTestCase, fixture

USER_INFO = "GET https://home.qwencloud.com/tool/user/info.json"
HUMAN = "POST https://home.qwencloud.com/data/api.json?product=ea-service&action=LoadHumanInfo"
SUMMARY = "POST https://home.qwencloud.com/data/api.json?product=BssOpenAPI-V3&action=GetSeatSubscriptionSummary"
DASHBOARD = "GET https://home.qwencloud.com/billing/subscription/token-plan-individual"
API = ("POST https://cs-data.qwencloud.com/data/api.json?action=IntlBroadScopeAspnGateway&product=sfm_bailian"
       "&api=zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/{}&_v=undefined")
COOKIE = "login_aliyunid_ticket=ticket-secret; login_aliyunid_csrf=csrf-fixture; cna=anon-1"


def team(summary):
    return {USER_INFO: fixture("qwencloud/user_info.json"), HUMAN: fixture("qwencloud/human_info.json"),
            SUMMARY: summary}


def individual(usage=None):
    return {DASHBOARD: fixture("qwencloud/dashboard.html"),
            API.format("usage"): usage if usage is not None else fixture("qwencloud/individual_usage.json"),
            API.format("subscription"): fixture("qwencloud/subscription.json")}


class QwenCloudTest(ProviderTestCase):
    provider = "qwencloud"

    def form(self, index):
        return {key: values[0] for key, values in parse_qs(self.transport.requests[index]["body"].decode()).items()}

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session_cookie(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "csrf=x; aliyun_lang=en"})))

    def test_team_credit_pool(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=team(fixture("qwencloud/team_summary.json")))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertAlmostEqual(credits["used"], 18626.06077004)
        self.assertEqual(credits["limit"], 25000.0)
        self.assertEqual(credits["resetAt"], "2026-12-31T12:00:00+00:00")
        self.assertEqual(record["detail"], "Standard Team, 1/1 seats")
        human, summary = self.form(1), self.form(2)
        self.assertEqual((human["product"], human["region"], human["sec_token"]),
                         ("ea-service", "ap-southeast-1", "team-sec-fixture"))
        self.assertEqual((summary["region"], summary["language"]), ("cn-hangzhou", "zh-CN"))
        self.assertEqual(json.loads(summary["params"]),
                         {"productCode": "sfm_tokenplanteams_dp_intl", "Nbid": "fixture-seller"})
        self.assertNoSecrets(record, "ticket-secret", "team-sec-fixture", "fixture-seller")

    def test_without_team_plan_reads_individual_windows(self):
        ctx = self.context(env={"QWEN_CLOUD_COOKIE": COOKIE},
                           routes={**team(fixture("qwencloud/team_none.json")), **individual()})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Standard")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertAlmostEqual(self.window(record, "5h")["usedPercentage"], 3.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T14:00:00+00:00")
        self.assertAlmostEqual(self.window(record, "7d")["usedPercentage"], 1.0)
        usage = self.form(4)
        self.assertEqual(set(usage), {"product", "action", "sec_token", "region", "language", "params"})
        self.assertEqual(usage["sec_token"], "individual-sec-fixture")
        params = json.loads(usage["params"])
        self.assertEqual(params["Data"]["cornerstoneParam"]["consoleSite"], "QWENCLOUD")
        self.assertEqual(params["Data"]["cornerstoneParam"]["X-Anonymous-Id"], "anon-1")
        self.assertEqual(self.transport.header(4, "x-csrf-token"), "csrf-fixture")
        self.assertEqual(json.loads(self.form(5)["params"])["Data"]["commodityCode"], "sfm_tokenplansolo_public_intl")

    def test_expired_team_plan_is_not_shown(self):
        summary = fixture("qwencloud/team_summary.json")
        summary["data"]["Data"]["EndTime"] = 1796000000000
        ctx = self.context(config={"cookie": COOKIE}, routes={**team(summary), **individual()})
        self.assertEqual([w["label"] for w in self.normalized(ctx)["windows"]], ["5h", "7d"])

    def test_legacy_subscription_summary_envelope(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            **team(fixture("qwencloud/team_none.json")),
            **individual(fixture("qwencloud/flat_subscription_summary.json"))})
        credits = self.window(self.normalized(ctx), "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (500.0, 2000.0))

    def test_team_failure_still_allows_individual_usage(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            USER_INFO: fixture("qwencloud/user_info.json"), HUMAN: (500, ""), **individual()})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_team_failure_is_reported_when_individual_also_fails(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            USER_INFO: fixture("qwencloud/user_info.json"), HUMAN: (500, ""),
            **individual(), API.format("usage"): (401, "")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("HTTP 500", record["detail"])

    def test_multiple_team_pools_are_not_summed(self):
        summary = fixture("qwencloud/team_summary.json")
        groups = summary["data"]["Data"]["SubscriptionGroupList"]
        summary["data"]["Data"]["SubscriptionGroupList"] = groups + groups
        ctx = self.context(config={"cookie": COOKIE}, routes={
            **team(summary), **individual(), API.format("usage"): (401, "")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("multiple credit pools", record["detail"])

    def test_expired_session(self):
        login = {"code": "ConsoleNeedLogin", "successResponse": False}
        ctx = self.context(config={"cookie": COOKIE}, routes={
            USER_INFO: login, DASHBOARD: '<a href="https://passport.alibabacloud.com/login">Sign in</a>'})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
