#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import unittest

from testkit import ProviderTestCase, fixture, load

BASE = "https://litellm.example.test"
KEY = f"GET {BASE}/key/info"
USER = f"GET {BASE}/user/info"
TEAM = f"GET {BASE}/team/info"
KEY_REPORT = f"GET {BASE}/key/spend/report"
USER_REPORT = f"GET {BASE}/user/spend/report"


class EndpointPolicyTest(unittest.TestCase):
    def test_policy(self):
        endpoint_url = load("_sdk").endpoint_url
        self.assertEqual(endpoint_url("https://gw.example.com/v1/"), "https://gw.example.com/v1")
        self.assertIsNone(endpoint_url("http://gw.example.com", http="private"))
        self.assertIsNone(endpoint_url("gw.example.com"))
        self.assertIsNone(endpoint_url("https://user:pw@gw.example.com"))
        self.assertIsNone(endpoint_url("https://gw.example.com/?x=1"))
        self.assertIsNone(endpoint_url("http://127.0.0.1:4000"))
        self.assertEqual(endpoint_url("http://127.0.0.1:4000", http="loopback"), "http://127.0.0.1:4000")
        self.assertIsNone(endpoint_url("http://192.168.1.5:4000", http="loopback"))
        for host in ("192.168.1.5", "10.1.2.3", "172.20.0.1", "169.254.1.1", "[fd00::1]", "gpu-box.local", "localhost"):
            self.assertIsNotNone(endpoint_url(f"http://{host}:4000", http="private"), host)
        self.assertIsNone(endpoint_url("http://172.32.0.1", http="private"))
        self.assertIsNone(endpoint_url("http://8.8.8.8", http="private"))


class LiteLLMTest(ProviderTestCase):
    provider = "litellm"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"baseUrl": BASE})))

    def test_key_without_base_url_asks_for_it(self):
        record = self.fetch(self.context(config={"apiKey": "sk-x"}))
        self.assertEqual(record["state"], "error")
        self.assertIn("baseUrl", record["detail"])

    def test_public_http_base_url_is_refused(self):
        record = self.fetch(self.context(config={"apiKey": "sk-x", "baseUrl": "http://litellm.example.test"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_personal_and_team_budgets(self):
        ctx = self.context(
            env={"LITELLM_API_KEY": "sk-litellm-secret", "LITELLM_BASE_URL": f"{BASE}/v1/"},
            routes={KEY: fixture("litellm/key_info.json"), USER: fixture("litellm/user_info.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        personal = self.window(record, "30d")
        self.assertEqual((personal["used"], personal["limit"], personal["remaining"], personal["currency"]), (60.0, 200.0, 140.0, "USD"))
        self.assertTrue(personal["resetAt"].startswith("2026-12-20"))
        team = self.window(record, "Team 7d")
        self.assertEqual((team["used"], team["limit"]), (250.0, 1000.0))
        self.assertEqual(self.transport.requests[1]["url"], f"{BASE}/user/info?user_id=user-1")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-litellm-secret")
        self.assertNoSecrets(record, "sk-litellm-secret", "someone@example.invalid", "Platform")

    def test_a_budget_without_its_spend_is_not_untouched(self):
        user = fixture("litellm/user_info.json")
        del user["user_info"]["spend"]
        ctx = self.context(
            env={"LITELLM_API_KEY": "sk-litellm-secret", "LITELLM_BASE_URL": BASE},
            routes={KEY: fixture("litellm/key_info.json"), USER: user, TEAM: (404, {})},
        )
        record = self.normalized(ctx)
        self.assertNotIn("30d", [item["label"] for item in record["windows"]])
        self.assertEqual(self.window(record, "Team 7d")["used"], 250.0)

    def test_member_budget_when_no_personal_budget(self):
        user = fixture("litellm/user_info.json")
        user["user_info"]["max_budget"] = None
        ctx = self.context(
            config={"apiKey": "sk-x", "baseUrl": "http://192.168.1.20:4000"},
            routes={
                "GET http://192.168.1.20:4000/key/info": fixture("litellm/key_info.json"),
                "GET http://192.168.1.20:4000/user/info": user,
                "GET http://192.168.1.20:4000/team/info": fixture("litellm/team_info.json"),
            },
        )
        record = self.normalized(ctx)
        personal = self.window(record, "Month")
        self.assertEqual((personal["used"], personal["limit"]), (12.5, 50.0))
        self.assertEqual([w["label"] for w in record["windows"]], ["Month", "Team 7d"])

    def test_team_only_key(self):
        key = copy.deepcopy(fixture("litellm/key_info.json"))
        key["info"]["user_id"] = None
        ctx = self.context(
            config={"apiKey": "sk-x", "baseUrl": BASE},
            routes={KEY: key, TEAM: fixture("litellm/team_info.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Team 7d"])

    def test_spend_report_fallback(self):
        ctx = self.context(
            config={"apiKey": "sk-x", "baseUrl": BASE},
            routes={KEY: (403, {}), KEY_REPORT: (404, {}), USER_REPORT: fixture("litellm/spend_report.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$4.75 user spend this month")
        self.assertIn("start_date=2026-12-01&end_date=2026-12-01", self.transport.requests[-1]["url"])

    def test_rejected_key(self):
        ctx = self.context(
            config={"apiKey": "bad", "baseUrl": BASE},
            routes={KEY: (401, {}), KEY_REPORT: (401, {}), USER_REPORT: (401, {})},
        )
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_mismatched_user_is_an_error(self):
        user = fixture("litellm/user_info.json")
        user["user_info"]["user_id"] = "someone-else"
        ctx = self.context(config={"apiKey": "sk-x", "baseUrl": BASE}, routes={KEY: fixture("litellm/key_info.json"), USER: user})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
