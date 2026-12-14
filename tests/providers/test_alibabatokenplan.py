#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from urllib.parse import parse_qs

from testkit import ProviderTestCase, fixture

INTL_DASHBOARD = "GET https://modelstudio.console.alibabacloud.com/ap-southeast-1/"
INTL_USER_INFO = "GET https://modelstudio.console.alibabacloud.com/tool/user/info.json"
INTL_TEAM = "POST https://modelstudio.console.alibabacloud.com/data/api.json"
CN_DASHBOARD = "GET https://bailian.console.aliyun.com/cn-beijing"
CN_USER_INFO = "GET https://bailian.console.aliyun.com/tool/user/info.json"
CN_RPC = "https://bailian-cs.console.aliyun.com/data/api.json?action=BroadScopeAspnGateway&product=sfm_bailian"
USAGE = "zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/usage"
SUBSCRIPTION = "zeldaHttp.apikeyMgr./tokenplan/personal/api/v2/subscription"
COOKIE = "login_aliyunid_ticket=ticket-secret; login_aliyunid_pk=1000; login_aliyunid_csrf=csrf-fixture"
TEAM_CLI = "/usr/bin/bl token-plan list-seats --page-no {} --page-size 10 --output json"
PERSONAL_CLI = ("/usr/bin/bl console call --api " + USAGE + " --data {{}} --console-region {} --console-site {} "
                "--output json")
HTML = '<script>window.ALIYUN_CONSOLE_CONFIG = { SEC_TOKEN: "sec-fixture" };</script>'


def rpc(api):
    return f"POST {CN_RPC}&api={api}&_v=undefined"


def seat(index, total, left):
    return {"SeatId": f"seat-{index}", "Status": "NORMAL", "StartTime": 1790942400000, "EndTime": 1813406400000,
            "EquityList": [{"EquityType": "CREDITS", "CycleStartTime": 1790942400000,
                            "CycleEndTime": 1798718400000, "CycleTotalValue": total, "CycleSurplusValue": left}]}


class AlibabaTokenPlanTest(ProviderTestCase):
    provider = "alibabatokenplan"

    def form(self, index):
        return {key: values[0] for key, values in parse_qs(self.transport.requests[index]["body"].decode()).items()}

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_cli_or_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_team_cli_sums_active_seats(self):
        ctx = self.context(programs=["bl"], env={"PATH": "/usr/bin", "DASHSCOPE_API_KEY": "sk-ambient"},
                           commands={TEAM_CLI.format(1): fixture("alibabatokenplan/cli_seats.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (3500.0, 10000.0, 6500.0))
        self.assertEqual(credits["resetAt"], "2026-12-31T12:00:00+00:00")
        self.assertEqual(record["detail"], "Token Plan")

    def test_team_cli_pages_and_keeps_secrets_out_of_the_child(self):
        first = {"Success": True, "Data": {"Items": [seat(i, 100, 50) for i in range(10)], "Total": 11,
                                           "PageNo": 1, "PageSize": 10}}
        second = {"Success": True, "Data": {"Items": [seat(10, 100, 0)], "Total": 11, "PageNo": 2, "PageSize": 10}}
        env_seen = []
        ctx = self.context(programs=["bl"], env={"PATH": "/usr/bin", "HOME": "/home/me", "DASHSCOPE_API_KEY": "sk"},
                           commands={TEAM_CLI.format(1): first, TEAM_CLI.format(2): second})
        runner = self.runner

        def spy(argv, timeout, stdin, env):
            env_seen.append(env)
            return runner(argv, timeout, stdin, env)

        ctx._runner = spy
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "Credits")["used"], 600.0)
        self.assertEqual(self.window(record, "Credits")["limit"], 1100.0)
        self.assertEqual(len(env_seen), 2)
        self.assertNotIn("DASHSCOPE_API_KEY", env_seen[0])
        self.assertEqual(env_seen[0]["DASHSCOPE_BASE_URL"], "https://dashscope-intl.aliyuncs.com")
        self.assertEqual(env_seen[0]["HOME"], "/home/me")

    def test_inconsistent_cli_pages_are_refused(self):
        page = fixture("alibabatokenplan/cli_seats.json")
        page["Data"]["Items"].append(dict(page["Data"]["Items"][0]))  # a duplicated seat
        page["Data"]["Total"] = 4
        ctx = self.context(programs=["bl"], commands={TEAM_CLI.format(1): page})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("unsupported", record["detail"])

    def test_personal_cli_windows(self):
        ctx = self.context(config={"region": "cn-personal"}, programs=["bl"], commands={
            PERSONAL_CLI.format("cn-beijing", "domestic"): fixture("alibabatokenplan/cli_personal.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 25.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T14:00:00+00:00")
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 70.0)
        self.assertEqual(record["url"],
                         "https://bailian.console.aliyun.com/cn-beijing?tab=plan#/efm/subscription/token-plan/personal")

    def test_personal_cli_expired_login_names_the_command(self):
        ctx = self.context(config={"region": "intl-personal"}, programs=["bl"], commands={
            PERSONAL_CLI.format("ap-southeast-1", "international"):
                (3, "", json.dumps(fixture("alibabatokenplan/cli_login_stderr.json")))})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("'bl auth login --oauth --console-site international'", record["detail"])

    def test_failed_cli_falls_back_to_the_console_cookie(self):
        ctx = self.context(config={"cookie": COOKIE}, programs=["bl"],
                           commands={TEAM_CLI.format(1): (1, "", "no credentials")},
                           routes={INTL_DASHBOARD: HTML, INTL_TEAM: fixture("alibabatokenplan/team_summary.json")})
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (125.0, 1000.0))
        self.assertEqual(credits["resetAt"], "2026-12-31T12:00:00+00:00")
        team = self.transport.requests[1]
        self.assertIn("action=GetSubscriptionSummary", team["url"])
        form = self.form(1)
        self.assertEqual(form["sec_token"], "sec-fixture")
        self.assertEqual(json.loads(form["params"]), {"ProductCode": "sfm_tokenplanteams_dp_intl"})
        self.assertEqual(self.transport.header(0, "Sec-Fetch-Mode"), "navigate")
        self.assertEqual(self.transport.header(1, "x-xsrf-token"), "csrf-fixture")
        self.assertNoSecrets(record, "ticket-secret", "sec-fixture", "csrf-fixture")

    def test_failed_cli_without_cookie_reports_the_cli(self):
        ctx = self.context(programs=["bl"], commands={TEAM_CLI.format(1): (1, "", "boom")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("Bailian CLI", record["detail"])

    def test_web_source_skips_the_cli_and_proceeds_without_sec_token(self):
        ctx = self.context(config={"cookie": COOKIE, "source": "web"}, programs=["bl"], routes={
            INTL_DASHBOARD: "<html></html>", INTL_USER_INFO: (404, ""),
            INTL_TEAM: fixture("alibabatokenplan/team_summary.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.runner.calls, [])
        self.assertNotIn("sec_token", self.form(2))

    def test_no_subscription_shows_no_window(self):
        ctx = self.context(env={"ALIBABA_TOKEN_PLAN_COOKIE": COOKIE}, routes={
            INTL_DASHBOARD: HTML, INTL_TEAM: fixture("alibabatokenplan/team_empty.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "No active Token Plan subscription")

    def test_personal_console_windows_and_tier(self):
        ctx = self.context(config={"cookie": COOKIE, "region": "cn-personal"}, routes={
            CN_DASHBOARD: HTML,
            rpc(SUBSCRIPTION): fixture("alibabatokenplan/subscription.json"),
            rpc(USAGE): fixture("alibabatokenplan/personal_usage.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 12.5)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 40.0)
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 5.0)
        self.assertEqual(self.window(record, "Month")["resetAt"], "2026-12-31T12:00:00+00:00")
        form = self.form(1)
        self.assertEqual((form["product"], form["action"], form["region"]),
                         ("sfm_bailian", "BroadScopeAspnGateway", "cn-beijing"))
        params = json.loads(form["params"])
        self.assertEqual(params["Data"]["commodityCode"], "sfm_tokenplansolo_public_cn")
        self.assertEqual(params["Data"]["cornerstoneParam"]["consoleSite"], "BAILIAN_ALIYUN")
        self.assertEqual(params["Data"]["cornerstoneParam"]["switchUserType"], 3)

    def test_personal_usage_without_windows_is_retried(self):
        answers = iter([fixture("alibabatokenplan/personal_empty.json"),
                        fixture("alibabatokenplan/personal_usage.json")])
        ctx = self.context(config={"cookie": COOKIE, "region": "cn-personal"}, routes={
            CN_DASHBOARD: HTML, rpc(SUBSCRIPTION): (500, ""), rpc(USAGE): {}})
        original = self.transport.__call__

        def transport(method, url, headers, body, timeout):
            if USAGE in url:
                self.transport.routes[rpc(USAGE)] = next(answers)
            return original(method, url, headers, body, timeout)

        ctx._transport = transport
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Personal")

    def test_workspace_denial_is_an_error_not_a_dead_session(self):
        ctx = self.context(config={"cookie": COOKIE, "region": "cn-personal"}, routes={
            CN_DASHBOARD: HTML, rpc(SUBSCRIPTION): (500, ""),
            rpc(USAGE): fixture("alibabatokenplan/workspace_denied.json")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("Workspace is not authorised", record["detail"])

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={INTL_DASHBOARD: HTML, INTL_TEAM: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_login_page_instead_of_json(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={
            INTL_DASHBOARD: HTML, INTL_TEAM: "<html><body>Please login</body></html>"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
