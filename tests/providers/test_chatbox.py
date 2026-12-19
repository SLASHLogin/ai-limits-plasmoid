#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

LICENSE = "GET https://api.chatboxai.app/api/license/detail/realtime"


class ChatboxTest(ProviderTestCase):
    provider = "chatbox"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_license_pools(self):
        ctx = self.context(config={"apiKey": "cbx-license-secret"}, routes={LICENSE: fixture("chatbox/license.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Plan", "Credits", "Top-up", "Images"])
        plan = self.window(record, "Plan")
        self.assertEqual((plan["used"], plan["limit"], plan["unit"]), (200, 1000, "count"))
        self.assertTrue(plan["resetAt"].startswith("2026-12-15"))
        self.assertEqual(self.window(record, "Credits")["remaining"], 400)
        self.assertIsNone(self.window(record, "Credits")["resetAt"])
        self.assertEqual(self.window(record, "Images")["remaining"], 17)
        self.assertEqual(record["detail"], "Chatbox AI Pro")
        self.assertEqual(self.transport.header(0, "Authorization"), "cbx-license-secret")
        self.assertEqual(self.transport.header(0, "Cache-Control"), "no-store")
        self.assertNoSecrets(record, "cbx-license-secret", "private-response-key")

    def test_expired_plan_and_combined_quota(self):
        license = fixture("chatbox/license.json")
        data = license["data"]
        data["token_expire_time"] = "2026-11-01T00:00:00Z"
        ctx = self.context(env={"CHATBOX_LICENSE_KEY": "k"}, routes={LICENSE: license})
        record = self.normalized(ctx)
        self.assertNotIn("Plan", [w["label"] for w in record["windows"]])
        self.assertEqual(record["detail"], "Chatbox AI Pro · Expired")

        del data["unified_token_usage_details"]
        data["token_expire_time"] = "2027-03-01T00:00:00Z"
        record = self.normalized(self.context(config={"apiKey": "k"}, routes={LICENSE: license}))
        quota = self.window(record, "Quota")
        self.assertEqual((quota["used"], quota["limit"]), (300, 1500))

    def test_malformed_key_is_not_sent(self):
        record = self.fetch(self.context(config={"apiKey": "two words"}))
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={LICENSE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
