#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

LOGIN = "GET https://ai.zoom.us/ai-computer/api/v1/login/?continue=https%3A%2F%2Fzoommate.zoom.us%2F"
STATUS = "GET https://ai.zoom.us/ai-computer/api/v1/credits/status"
STATUS_ALT = "GET https://zoommate.zoom.us/ai-computer/api/v1/credits/status"
CURL = (
    "curl 'https://zoommate.zoom.us/ai-computer/api/v1/credits/status' "
    "-H 'authorization: Bearer captured-secret' -H 'accept: application/json' "
    "-H 'origin: https://evil.example' -H 'x-other: dropped'"
)


class ZoomMateTest(ProviderTestCase):
    provider = "zoommate"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_cookie_mints_token_then_reads_credits(self):
        ctx = self.context(
            config={"cookie": "_zm_ssid=cookie-secret"},
            routes={LOGIN: fixture("zoommate/login.json"), STATUS: fixture("zoommate/status.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (250, 1000))
        self.assertTrue(credits["resetAt"].startswith("2026-12-03T00:00"))
        self.assertIsNone(self.transport.header(0, "Authorization"))
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer minted-token-fixture")
        self.assertEqual(self.transport.header(1, "Cookie"), "_zm_ssid=cookie-secret")
        self.assertNoSecrets(record, "cookie-secret", "minted-token-fixture", "person@example.test")

    def test_curl_capture_uses_its_authorization(self):
        ctx = self.context(config={"cookie": CURL}, routes={STATUS_ALT: fixture("zoommate/status.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer captured-secret")
        self.assertEqual(self.transport.header(0, "Origin"), "https://zoommate.zoom.us")
        self.assertIsNone(self.transport.header(0, "x-other"))

    def test_capture_of_another_request_is_refused(self):
        curl = CURL.replace("credits/status", "credits/history")
        self.assertEqual(self.fetch(self.context(config={"cookie": curl}))["state"], "unauthenticated")

    def test_failover_to_second_host(self):
        ctx = self.context(
            config={"cookie": "_zm_ssid=x"},
            routes={LOGIN: fixture("zoommate/login.json"), STATUS: (502, ""), STATUS_ALT: fixture("zoommate/status.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": "_zm_ssid=old"}, routes={LOGIN: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_unlimited_plan_has_no_window(self):
        status = fixture("zoommate/status.json")
        status["data"]["credit_status"]["is_unlimited"] = True
        ctx = self.context(config={"cookie": "_zm_ssid=x"},
                           routes={LOGIN: fixture("zoommate/login.json"), STATUS: status})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Unlimited credits")

    def test_missing_budget_cap_is_error_and_bad_curl_port_is_unauthenticated(self):
        ctx = self.context(config={"cookie": "_zm_ssid=x"}, routes={
            LOGIN: fixture("zoommate/login.json"),
            STATUS: {"data": {"credit_status": {}}},
        })
        self.assertEqual(self.fetch(ctx)["state"], "error")
        bad_curl = "curl 'https://ai.zoom.us:99999/ai-computer/api/v1/credits/status' -H 'authorization: Bearer x'"
        self.assertEqual(self.fetch(self.context(config={"cookie": bad_curl}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
