#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

TOKEN_PLAN = "GET https://api.minimax.io/v1/token_plan/remains"
LEGACY = "GET https://api.minimax.io/v1/api/openplatform/coding_plan/remains"
CN_TOKEN_PLAN = "GET https://api.minimaxi.com/v1/token_plan/remains"
CN_LEGACY = "GET https://api.minimaxi.com/v1/api/openplatform/coding_plan/remains"
PAGE = "GET https://platform.minimax.io/user-center/payment/coding-plan?cycle_type=3"
WEB_REMAINS = "GET https://platform.minimax.io/v1/api/openplatform/coding_plan/remains"
CN_PAGE = "GET https://platform.minimax.cn/console/usage"
CN_CURRENT = "GET https://www.minimax.cn/backend/account/token_plan/remains_percent"
JSON = {"Content-Type": "application/json; charset=utf-8"}
HTML = {"Content-Type": "text/html; charset=utf-8"}


class MiniMaxTest(ProviderTestCase):
    provider = "minimax"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_coding_plan_key_reads_token_plan_windows_and_points(self):
        ctx = self.context(config={"apiKey": "sk-cp-secret"}, routes={TOKEN_PLAN: fixture("minimax/token-plan.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Speech 1d"])
        session = self.window(record, "5h")
        self.assertEqual(session["usedPercentage"], 4.0)
        self.assertEqual(session["resetAt"], "2026-12-01T15:00:00+00:00")
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 1.0)
        speech = self.window(record, "Speech 1d")
        self.assertEqual((speech["used"], speech["limit"], speech["remaining"]), (5000, 20000, 15000))
        self.assertEqual(record["balances"], [{"id": "points", "label": "Points", "amount": 14000, "unit": "points"}])
        self.assertEqual(record["detail"], "Token Plan Plus")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-cp-secret")
        self.assertNoSecrets(record, "sk-cp-secret")

    def test_legacy_endpoint_when_token_plan_is_missing(self):
        ctx = self.context(env={"MINIMAX_CODING_API_KEY": "sk-cp-k", "MINIMAX_API_KEY": "sk-api-other"},
                           routes={TOKEN_PLAN: (404, ""), LEGACY: fixture("minimax/token-plan.json")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer sk-cp-k")

    def test_key_rejected_globally_is_retried_on_the_china_host(self):
        ctx = self.context(config={"apiKey": "sk-cp-cn"}, routes={
            TOKEN_PLAN: (401, {}), LEGACY: (401, {}), CN_TOKEN_PLAN: fixture("minimax/token-plan.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["url"], "https://platform.minimax.cn/console/usage")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "sk-cp-bad"}, routes={
            TOKEN_PLAN: (401, {}), LEGACY: (401, {}), CN_TOKEN_PLAN: (401, {}), CN_LEGACY: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_status_code_1004_counts_as_rejected(self):
        payload = {"base_resp": {"status_code": 1004, "status_msg": "cookie is missing, log in again"}}
        ctx = self.context(config={"apiKey": "sk-cp-k", "region": "cn"},
                           routes={CN_TOKEN_PLAN: payload, CN_LEGACY: payload})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_key_falls_back_to_the_cookie(self):
        ctx = self.context(config={"apiKey": "sk-cp-bad", "cookie": "HERTZ-SESSION=web-secret"}, routes={
            TOKEN_PLAN: (401, {}), LEGACY: (401, {}), CN_TOKEN_PLAN: (401, {}), CN_LEGACY: (401, {}),
            PAGE: (200, fixture("minimax/coding-plan-page.html"), HTML)})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Coding Plan Pro")
        page_request = self.transport.requests[-1]
        self.assertEqual(page_request["headers"]["Cookie"], "HERTZ-SESSION=web-secret")
        self.assertEqual(page_request["headers"]["Authorization"], "Bearer web-secret")
        self.assertNoSecrets(record, "web-secret", "sk-cp-bad")

    def test_cookie_page_next_data_counts(self):
        ctx = self.context(config={"cookie": "Cookie: session=abc"},
                           routes={PAGE: (200, fixture("minimax/coding-plan-page.html"), HTML)})
        record = self.normalized(ctx)
        session = self.window(record, "5h")
        self.assertEqual((session["used"], session["limit"]), (300, 1500))
        self.assertEqual(len(self.transport.requests), 1)
        self.assertNotIn("Authorization", self.transport.requests[0]["headers"])

    def test_standard_key_skips_the_api(self):
        ctx = self.context(config={"apiKey": "sk-api-plain"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_china_cookie_reads_current_percent_endpoint_with_boost(self):
        raw = ("curl 'https://www.minimax.cn/backend/account/token_plan/remains_percent' "
               "-H 'authorization: Bearer tok.en' -H 'x-group-id: 123456' -H 'cookie: _token=cn-secret; a=b'")
        ctx = self.context(config={"cookie": raw, "region": "china"}, routes={
            CN_PAGE: (200, "<html><body><div id='app'></div></body></html>", HTML),
            CN_CURRENT: (200, fixture("minimax/remains-percent.json"), JSON)})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 8.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T13:00:00+00:00")
        self.assertAlmostEqual(self.window(record, "7d")["usedPercentage"], 30.0)
        current = self.transport.requests[1]["headers"]
        self.assertEqual(current["Cookie"], "_token=cn-secret; a=b")
        self.assertEqual(current["Authorization"], "Bearer tok.en")
        self.assertEqual(current["X-Group-Id"], "123456")
        self.assertEqual(current["Origin"], "https://platform.minimax.cn")
        self.assertNoSecrets(record, "cn-secret", "tok.en")

    def test_china_falls_back_to_legacy_remains_with_group_id(self):
        ctx = self.context(config={"cookie": "_token=x", "region": "cn", "groupId": "98765"}, routes={
            CN_PAGE: (302, ""), CN_CURRENT: (404, ""),
            "GET https://platform.minimaxi.com/v1/api/openplatform/coding_plan/remains?GroupId=98765":
                (200, fixture("minimax/token-plan.json"), JSON)})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual([r["url"].split("/")[2] for r in self.transport.requests],
                         ["platform.minimax.cn", "www.minimax.cn", "platform.minimaxi.com"])

    def test_multi_service_schema(self):
        ctx = self.context(config={"cookie": "_token=x"}, routes={
            PAGE: (404, ""), WEB_REMAINS: (200, fixture("minimax/services.json"), JSON)})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "Speech 1d"])
        session = self.window(record, "5h")
        self.assertEqual((session["used"], session["limit"]), (300, 1500))
        self.assertEqual(session["resetAt"], "2026-12-01T15:00:00+00:00")
        self.assertEqual(self.window(record, "Speech 1d")["resetAt"], "2026-12-01T16:00:00+00:00")

    def test_signed_out_page_is_unauthenticated(self):
        ctx = self.context(config={"cookie": "session=old"},
                           routes={PAGE: (200, fixture("minimax/signed-out.html"), HTML)})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("cookie", record["detail"])

    def test_unlimited_plan_has_no_windows(self):
        payload = {"base_resp": {"status_code": 0}, "model_remains": [{
            "model_name": "general", "current_interval_used_percent": "0%", "current_interval_total_percent": "0%",
            "current_interval_status": 3, "current_weekly_used_percent": "0%",
            "current_weekly_total_percent": "100%", "current_weekly_status": 3}]}
        ctx = self.context(config={"apiKey": "sk-cp-k"}, routes={TOKEN_PLAN: payload})
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Unlimited")

    def test_browser_cookie_needs_a_session_cookie(self):
        settings = {"browserCookies": {"enabled": True}}
        self.assertIsNone(self.fetch(self.context(settings=settings, browser_cookie="analytics=1")))
        ctx = self.context(settings=settings, browser_cookie="HERTZ-SESSION=s",
                           routes={PAGE: (200, fixture("minimax/coding-plan-page.html"), HTML)})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_server_error(self):
        ctx = self.context(config={"apiKey": "sk-cp-k"}, routes={TOKEN_PLAN: (500, "")})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_extreme_timestamps_and_offsets_do_not_crash(self):
        payload = {"base_resp": {"status_code": 0}, "model_remains": [{
            "model_name": "general", "current_interval_total_count": 100,
            "current_interval_usage_count": 50, "end_time": 10**20, "remains_time": 10**20,
            "current_interval_total_percent": "1e308%",
        }]}
        ctx = self.context(config={"apiKey": "sk-cp-k"}, routes={TOKEN_PLAN: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        html = "<html><body>Starter plan 25% used resets in 999999999999 days</body></html>"
        ctx = self.context(config={"cookie": "_token=x"}, routes={
            PAGE: (200, html, HTML), WEB_REMAINS: (404, ""),
            "GET https://www.minimax.io/v1/api/openplatform/coding_plan/remains": (404, ""),
        })
        self.assertEqual(self.fetch(ctx)["state"], "ok")


if __name__ == "__main__":
    unittest.main()
