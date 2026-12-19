#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest

from testkit import FIXED_NOW, ProviderTestCase, fixture

CODE = "GET https://api.kimi.com/coding/v1/usages"
CODE_INTL = "GET https://api.kimi.ai/coding/v1/usages"
WEB = "POST https://www.kimi.com/apiv2/"
GET_USAGES = WEB + "kimi.gateway.billing.v1.BillingService/GetUsages"
STATS = WEB + "kimi.gateway.membership.v2.MembershipService/GetSubscriptionStats"
PLAN = WEB + "kimi.gateway.membership.v2.MembershipService/GetSubscription"
CLI_FILE = ".kimi-code/credentials/kimi-code.json"


def jwt(claims):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'HS256'})}.{part(claims)}.c2lnbmF0dXJl"


WEB_TOKEN = jwt({"device_id": "dev-fixture", "ssid": "ssid-fixture", "sub": "user-fixture"})


def cli_login(expires_in):
    return {"access_token": "cli-access-secret", "refresh_token": "cli-refresh-secret",
            "expires_at": FIXED_NOW.timestamp() + expires_in}


class KimiTest(ProviderTestCase):
    provider = "kimi"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_reads_code_quota(self):
        ctx = self.context(config={"apiKey": "kimi-key-secret"}, routes={CODE: fixture("kimi/code_usages.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        # Counts for the same 5-hour period read higher than the ratio pool, so they win.
        session = self.window(record, "5h")
        self.assertEqual((session["used"], session["limit"]), (50, 200))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 25.0)
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 42.0)
        self.assertEqual(record["detail"], "Moderato")
        self.assertEqual(record["url"], "https://www.kimi.com/code/console")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer kimi-key-secret")
        self.assertEqual(len(self.transport.requests), 1)
        self.assertNoSecrets(record, "kimi-key-secret")

    def test_web_session_enriches_api_usage(self):
        payload = fixture("kimi/code_usages.json")
        del payload["user"]
        del payload["usages"]["limit_month_total"]
        ctx = self.context(
            config={"apiKey": "kimi-key", "cookie": f"other=1; kimi-auth={WEB_TOKEN}"},
            routes={CODE: payload, STATS: fixture("kimi/subscription_stats.json"),
                    PLAN: fixture("kimi/subscription.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month", "Code 7d"])
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 35.0)
        self.assertEqual(self.window(record, "Code 7d")["usedPercentage"], 60.0)
        self.assertEqual(record["detail"], "Allegro")
        stats = next(r for r in self.transport.requests if r["url"].endswith("GetSubscriptionStats"))
        self.assertEqual(stats["headers"]["Cookie"], f"kimi-auth={WEB_TOKEN}")
        self.assertEqual(stats["headers"]["x-msh-device-id"], "dev-fixture")
        self.assertEqual(stats["headers"]["x-traffic-id"], "user-fixture")
        self.assertNoSecrets(record, WEB_TOKEN)

    def test_api_month_pool_wins_and_failed_enrichment_keeps_quota(self):
        ctx = self.context(config={"apiKey": "kimi-key", "cookie": WEB_TOKEN},
                           routes={CODE: fixture("kimi/code_usages.json"), STATS: (503, "")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 42.0)

    def test_fresh_cli_token_with_device_identity(self):
        ctx = self.context(
            files={CLI_FILE: cli_login(900), ".kimi-code/device_id": "device-fixture\n"},
            routes={CODE: fixture("kimi/code_usages.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cli-access-secret")
        self.assertEqual(self.transport.header(0, "X-Msh-Platform"), "kimi_code_cli")
        self.assertEqual(self.transport.header(0, "X-Msh-Device-Id"), "device-fixture")
        self.assertNoSecrets(record, "cli-access-secret", "cli-refresh-secret")

    def test_stale_cli_token_is_not_refreshed(self):
        ctx = self.context(files={CLI_FILE: cli_login(30)})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("run kimi", record["detail"])
        self.assertEqual(self.transport.requests, [])

    def test_stale_cli_token_falls_back_to_web_session(self):
        ctx = self.context(
            files={CLI_FILE: cli_login(-600)},
            env={"KIMI_AUTH_TOKEN": WEB_TOKEN},
            routes={GET_USAGES: fixture("kimi/web_usages.json"), STATS: (500, ""), PLAN: (500, "")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        session = self.window(record, "5h")
        self.assertEqual((session["used"], session["limit"]), (139, 200))
        weekly = self.window(record, "7d")
        self.assertEqual((weekly["used"], weekly["limit"]), (100, 1024))
        usages = next(r for r in self.transport.requests if r["url"].endswith("GetUsages"))
        self.assertEqual(json.loads(usages["body"]), {"scope": ["FEATURE_CODING"]})

    def test_rejected_api_key_falls_through_to_cli(self):
        ctx = self.context(
            config={"apiKey": "bad"}, files={CLI_FILE: cli_login(900)},
            routes={CODE: (401, {"error": "unauthorized"})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("CLI token rejected", record["detail"])
        self.assertEqual(len(self.transport.requests), 2)

    def test_rejected_api_key(self):
        ctx = self.context(env={"KIMI_CODE_API_KEY": "bad"}, routes={CODE: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_international_region_uses_kimi_ai_and_ignores_cli_login(self):
        ctx = self.context(config={"apiKey": "intl-key", "region": "international"},
                           files={CLI_FILE: cli_login(900)},
                           routes={CODE_INTL: fixture("kimi/code_usages.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["url"], "https://www.kimi.ai/code/console")
        self.assertEqual(len(self.transport.requests), 1)

    def test_browser_cookie_web_session(self):
        ctx = self.context(settings={"browserCookies": {"enabled": True}},
                           browser_cookie=f"kimi-auth={WEB_TOKEN}; theme=dark",
                           routes={GET_USAGES: fixture("kimi/web_usages.json"),
                                   STATS: fixture("kimi/subscription_stats.json"),
                                   PLAN: fixture("kimi/subscription.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month", "Code 7d"])
        self.assertEqual(record["detail"], "Allegro")

    def test_expired_web_session(self):
        ctx = self.context(config={"cookie": WEB_TOKEN}, routes={GET_USAGES: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_lapsed_code_plan_keeps_membership_quota(self):
        ctx = self.context(config={"cookie": WEB_TOKEN},
                           routes={GET_USAGES: {"usages": []}, STATS: fixture("kimi/subscription_stats.json"),
                                   PLAN: {"subscription": None}})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Month", "Code 7d"])

    def test_web_answer_without_any_usage_is_an_error(self):
        ctx = self.context(config={"cookie": WEB_TOKEN},
                           routes={GET_USAGES: {"usages": []}, STATS: {}, PLAN: {}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_cookie_without_kimi_auth(self):
        record = self.fetch(self.context(config={"cookie": "session=abc"}))
        self.assertEqual(record["state"], "unauthenticated")

    def test_insecure_base_url_override(self):
        ctx = self.context(config={"apiKey": "k"}, env={"KIMI_CODE_BASE_URL": "http://example.test"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_base_url_override_endpoint(self):
        ctx = self.context(config={"apiKey": "k", "baseUrl": "https://proxy.example.test/coding/v1/"},
                           routes={"GET https://proxy.example.test/coding/v1/usages": fixture("kimi/code_usages.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_ratio_only_response_and_unknown_count(self):
        payload = {"usages": {"limit_7d": {"used_ratio": 0.125}, "limit_5h": {"used_ratio": 1.5}},
                   "usage": {"limit": "100", "used": "oops", "remaining": "500"}}
        ctx = self.context(config={"apiKey": "k"}, routes={CODE: payload})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 100.0)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 12.5)

    def test_response_without_quota_is_an_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes={CODE: {"usages": {}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
