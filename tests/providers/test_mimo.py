#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CN = "GET https://token-plan-cn.xiaomimimo.com/v1/platform/token_plan"
SGP = "GET https://token-plan-sgp.xiaomimimo.com/v1/platform/token_plan"
BALANCE = "GET https://mimo.mi.com/api/v1/balance"
DETAIL = "GET https://mimo.mi.com/api/v1/tokenPlan/detail"
USAGE = "GET https://mimo.mi.com/api/v1/tokenPlan/usage"
COOKIE = "mimo-mi-st_serviceToken=svc-secret; userId=1001; tracking=xyz"
LOCAL = ".codexbar/mimo-local-usage.json"


def console_routes(**overrides):
    routes = {BALANCE: fixture("mimo/balance.json"), DETAIL: fixture("mimo/token_plan_detail.json"),
              USAGE: fixture("mimo/token_plan_usage.json")}
    routes.update(overrides)
    return routes


class MiMoTest(ProviderTestCase):
    provider = "mimo"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_token_plan_key(self):
        ctx = self.context(config={"apiKey": "tp-secret"}, routes={CN: fixture("mimo/token_plan.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (1400000000, 4100000000, 2700000000))
        self.assertEqual(credits["resetAt"], "2026-12-11T23:59:59+00:00")
        self.assertEqual(record["detail"], "Lite")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer tp-secret")
        self.assertNoSecrets(record, "tp-secret")

    def test_singapore_region_from_environment(self):
        ctx = self.context(env={"MIMO_API_KEY": "tp-k", "MIMO_TOKEN_PLAN_REGION": "sgp"},
                           routes={SGP: fixture("mimo/token_plan.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_unknown_region(self):
        ctx = self.context(config={"apiKey": "tp-k", "region": "eu"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_inconsistent_token_plan_counts(self):
        payload = fixture("mimo/token_plan.json")
        payload["quota"]["remaining_credits"] = 5
        ctx = self.context(config={"apiKey": "tp-k"}, routes={CN: payload})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key_never_falls_back_to_cookie(self):
        ctx = self.context(config={"apiKey": "tp-bad", "cookie": COOKIE}, routes={CN: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 1)

    def test_console_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=console_routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 50.0, "currency": "USD"}])
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (10100000, 200000000))
        self.assertEqual(credits["resetAt"], "2026-12-04T23:59:59+00:00")
        self.assertEqual(record["detail"], "Standard")
        # Only the MiMo cookies are forwarded.
        self.assertEqual(self.transport.header(0, "Cookie"), "mimo-mi-st_serviceToken=svc-secret; userId=1001")
        self.assertNoSecrets(record, "svc-secret")

    def test_console_balance_without_token_plan(self):
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie=COOKIE,
                           routes=console_routes(**{DETAIL: (500, ""), USAGE: {"code": 0, "data": {}}}))
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 50.0)

    def test_cookie_without_user_id(self):
        record = self.fetch(self.context(config={"cookie": "mimo-mi-st_serviceToken=svc"}))
        self.assertEqual(record["state"], "unauthenticated")

    def test_expired_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_balance_error_code(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: {"code": 500, "message": "busy"}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("busy", record["detail"])

    def test_insecure_api_url_override(self):
        ctx = self.context(config={"cookie": COOKIE}, env={"MIMO_API_URL": "http://mimo.test"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_bare_host_api_url_override(self):
        ctx = self.context(config={"cookie": COOKIE}, env={"MIMO_API_URL": "mimo.test/api/v1"},
                           routes={"GET https://mimo.test/api/v1/balance": fixture("mimo/balance.json"),
                                   "GET https://mimo.test/api/v1/tokenPlan/detail": (404, ""),
                                   "GET https://mimo.test/api/v1/tokenPlan/usage": (404, "")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_rejected_session_falls_back_to_local_cache(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: (403, {})},
                           files={LOCAL: fixture("mimo/local_usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Local · 1.5k today · 1.5M week · 3.5M total · 7 sessions")

    def test_local_cache_alone_and_stale(self):
        payload = fixture("mimo/local_usage.json")
        payload["updated_at"] = "2026-11-28T12:00:00Z"
        ctx = self.context(env={"MIMO_LOCAL_USAGE_PATH": "~/cache/mimo.json"}, files={"cache/mimo.json": payload})
        record = self.fetch(ctx)
        self.assertTrue(record["detail"].endswith("· stale 3d"))

    def test_local_cache_not_used_for_network_errors(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BALANCE: (502, "")},
                           files={LOCAL: fixture("mimo/local_usage.json")})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
