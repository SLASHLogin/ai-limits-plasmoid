#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from urllib.parse import parse_qs

from testkit import ProviderTestCase, fixture

INTL_DASHBOARD = "GET https://modelstudio.console.alibabacloud.com/ap-southeast-1/"
INTL_USER_INFO = "GET https://modelstudio.console.alibabacloud.com/tool/user/info.json"
INTL_RPC = "POST https://bailian-singapore-cs.alibabacloud.com/data/api.json"
INTL_API = "POST https://modelstudio.console.alibabacloud.com/data/api.json"
CN_DASHBOARD = "GET https://bailian.console.aliyun.com/cn-beijing/"
CN_USER_INFO = "GET https://bailian.console.aliyun.com/tool/user/info.json"
CN_RPC = "POST https://bailian-cs.console.aliyun.com/data/api.json"
CN_API = "POST https://bailian.console.aliyun.com/data/api.json"
COOKIE = "login_aliyunid_ticket=ticket-secret; login_aliyunid_pk=1000; login_aliyunid_csrf=csrf-fixture; cna=anon+1"


class AlibabaTest(ProviderTestCase):
    provider = "alibaba"

    def form(self, index):
        return {key: values[0] for key, values in parse_qs(self.transport.requests[index]["body"].decode()).items()}

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_cookie_or_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_console_session_reads_the_active_plan_windows(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            INTL_DASHBOARD: fixture("alibaba/dashboard.html"),
            INTL_RPC: fixture("alibaba/quota.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Coding Plan Pro")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        five = self.window(record, "5h")
        self.assertEqual((five["used"], five["limit"]), (52, 1000))
        self.assertEqual(five["resetAt"], "2026-12-01T14:00:00+00:00")
        self.assertEqual((self.window(record, "7d")["used"], self.window(record, "7d")["limit"]), (800, 5000))
        self.assertEqual(self.window(record, "Month")["limit"], 20000)
        self.assertEqual(self.window(record, "Month")["resetAt"], "2026-12-31T12:00:00+00:00")

        rpc = self.transport.requests[1]
        self.assertIn("action=IntlBroadScopeAspnGateway", rpc["url"])
        self.assertEqual(self.transport.header(1, "Cookie"), COOKIE)
        self.assertEqual(self.transport.header(1, "x-csrf-token"), "csrf-fixture")
        form = self.form(1)
        self.assertEqual(form["sec_token"], "sec-fixture-token")
        self.assertEqual(form["region"], "ap-southeast-1")
        params = json.loads(form["params"])
        self.assertEqual(params["Data"]["queryCodingPlanInstanceInfoRequest"]["commodityCode"],
                         "sfm_codingplan_public_intl")
        self.assertEqual(params["Data"]["cornerstoneParam"]["X-Anonymous-Id"], "anon+1")
        self.assertNoSecrets(record, "ticket-secret", "sec-fixture-token", "csrf-fixture")

    def test_sec_token_falls_back_to_user_info(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            INTL_DASHBOARD: "<html>no token here</html>",
            INTL_USER_INFO: {"code": "200", "data": json.dumps({"secToken": "info-token"})},
            INTL_RPC: fixture("alibaba/quota.json"),
        })
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.form(2)["sec_token"], "info-token")

    def test_international_login_failure_retries_china_mainland(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            INTL_DASHBOARD: fixture("alibaba/dashboard.html"),
            INTL_RPC: fixture("alibaba/need_login.json"),
            CN_DASHBOARD: fixture("alibaba/dashboard.html"),
            CN_RPC: fixture("alibaba/quota.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.form(3)["region"], "cn-beijing")
        self.assertIn("action=BroadScopeAspnGateway", self.transport.requests[3]["url"])
        self.assertEqual(record["url"], "https://bailian.console.aliyun.com/cn-beijing/?tab=model#/efm/coding_plan")

    def test_china_region_goes_straight_to_bailian(self):
        ctx = self.context(config={"cookie": COOKIE, "region": "cn"}, routes={
            CN_DASHBOARD: fixture("alibaba/dashboard.html"),
            CN_RPC: fixture("alibaba/quota.json"),
        })
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(len(self.transport.requests), 2)

    def test_dead_session_falls_back_to_the_api_key(self):
        ctx = self.context(config={"cookie": COOKIE}, env={"DASHSCOPE_API_KEY": "sk-dash-secret"}, routes={
            INTL_DASHBOARD: fixture("alibaba/dashboard.html"),
            INTL_RPC: fixture("alibaba/need_login.json"),
            CN_DASHBOARD: fixture("alibaba/dashboard.html"),
            CN_RPC: fixture("alibaba/need_login.json"),
            INTL_API: fixture("alibaba/quota.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        api = self.transport.requests[-1]
        self.assertIn("api=queryCodingPlanInstanceInfoV2", api["url"])
        self.assertIn("currentRegionId=ap-southeast-1", api["url"])
        self.assertEqual(self.transport.header(len(self.transport.requests) - 1, "Authorization"),
                         "Bearer sk-dash-secret")
        self.assertEqual(self.transport.header(len(self.transport.requests) - 1, "X-DashScope-API-Key"),
                         "sk-dash-secret")
        self.assertEqual(json.loads(api["body"]), {"queryCodingPlanInstanceInfoRequest": {
            "commodityCode": "sfm_codingplan_public_intl"}})
        self.assertNoSecrets(record, "sk-dash-secret", "ticket-secret")

    def test_rejected_api_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={INTL_API: (401, {}), CN_API: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_api_key_refused_by_the_console_is_not_retried(self):
        ctx = self.context(config={"apiKey": "sk"}, routes={INTL_API: fixture("alibaba/need_login.json")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("not available to API keys", record["detail"])
        self.assertEqual(len(self.transport.requests), 1)

    def test_session_without_any_sec_token_is_a_login_failure(self):
        ctx = self.context(config={"cookie": "login_aliyunid_ticket=t", "region": "china"}, routes={
            CN_DASHBOARD: (302, ""), CN_USER_INFO: (401, {}),
        })
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_active_plan_without_counters_shows_the_plan_only(self):
        payload = {"data": {"codingPlanInstanceInfos": [{"planName": "Coding Plan Pro", "status": "VALID"}]},
                   "status_code": 0}
        ctx = self.context(config={"apiKey": "sk", "region": "china"}, routes={CN_API: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Coding Plan Pro")

    def test_lapsed_five_hour_refresh_moves_to_the_next_window(self):
        payload = {"codingPlanQuotaInfo": {"per5HourUsedQuota": 0, "per5HourTotalQuota": 600,
                                           "per5HourQuotaNextRefreshTime": "2026-12-01T11:00:00Z"}}
        ctx = self.context(config={"apiKey": "sk", "region": "china"}, routes={CN_API: payload})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T16:00:00+00:00")
        self.assertEqual(self.window(record, "5h")["remaining"], 600)


if __name__ == "__main__":
    unittest.main()
