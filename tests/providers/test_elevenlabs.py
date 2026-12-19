#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

SUBSCRIPTION = "GET https://api.elevenlabs.io/v1/user/subscription"


class ElevenLabsTest(ProviderTestCase):
    provider = "elevenlabs"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credits_and_voice_slots(self):
        ctx = self.context(config={"apiKey": "xi-secret"}, routes={SUBSCRIPTION: fixture("elevenlabs/subscription.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (31000, 100000, 69000))
        self.assertEqual(credits["resetAt"], "2026-01-01T00:00:00+00:00")
        self.assertEqual((self.window(record, "Voices")["used"], self.window(record, "Voices")["limit"]), (3, 30))
        self.assertEqual(self.window(record, "Pro voices")["remaining"], 0)
        self.assertEqual(record["detail"], "Creator")
        self.assertEqual(self.transport.header(0, "xi-api-key"), "xi-secret")
        self.assertIsNone(self.transport.header(0, "Authorization"))
        self.assertNoSecrets(record, "xi-secret")

    def test_status_suffix_and_environment_key(self):
        payload = fixture("elevenlabs/subscription.json")
        payload["status"] = "past_due"
        payload["voice_limit"] = 0
        ctx = self.context(env={"XI_API_KEY": "env"}, routes={SUBSCRIPTION: payload})
        record = self.fetch(ctx)
        self.assertEqual(record["detail"], "Creator · past_due")
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits", "Pro voices"])

    def test_base_url_override(self):
        ctx = self.context(
            config={"apiKey": "k", "baseUrl": "proxy.example.test/v1"},
            routes={"GET https://proxy.example.test/v1/user/subscription": fixture("elevenlabs/subscription.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        ctx = self.context(config={"apiKey": "k"}, env={"ELEVENLABS_API_URL": "http://proxy.example.test"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key_and_missing_permission(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={SUBSCRIPTION: (401, {"detail": {"status": "invalid_api_key"}})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "k"}, routes={SUBSCRIPTION: (401, {"detail": {"code": "missing_permissions"}})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "forbidden")
        self.assertIn("user_read", record["detail"])

    def test_malformed_subscription(self):
        ctx = self.context(config={"apiKey": "k"}, routes={SUBSCRIPTION: {"character_count": "many", "character_limit": 1}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
