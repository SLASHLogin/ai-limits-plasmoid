#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

KEY = "POST https://api.meta.ai/muse-code/key"
ME = "GET https://dev.meta.ai/api/auth/me"
TEAMS = "GET https://dev.meta.ai/api/portal/teams"
QUOTA = "GET https://dev.meta.ai/api/portal/teams/424242424242/subscription-quota"
MEMBERS = "GET https://dev.meta.ai/api/portal/teams/424242424242/members"
AUTH = {".config/muse/auth.json": fixture("muse/auth.json")}
COOKIE = "llama_dev_sess=fixture-session"


class MuseTest(ProviderTestCase):
    provider = "muse"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_muse_login(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_subscription_windows_from_the_file_login(self):
        ctx = self.context(files=AUTH, routes={KEY: fixture("muse/key.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 96)
        self.assertTrue(self.window(record, "5h")["resetAt"].startswith("2026-12-01T18:30"))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 40)
        self.assertEqual(record["detail"], "Muse Code Power Usage")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer dca:fixture-device-token")
        self.assertEqual(self.transport.header(0, "x-api-version"), "1.0.0")
        self.assertEqual(self.transport.requests[0]["body"], b"{}")
        self.assertNoSecrets(record, "dca:fixture-device-token", "fixture-inference-key", "Visa", "ada@example.com")

    def test_auth_path_override_and_pasted_token(self):
        ctx = self.context(env={"MUSE_AUTH_PATH": "~/muse-login.json"},
                           files={"muse-login.json": fixture("muse/auth.json")},
                           routes={KEY: fixture("muse/key.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        ctx = self.context(config={"accessToken": "dca:pasted"}, routes={KEY: fixture("muse/key.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer dca:pasted")

    def test_keyring_login_cannot_be_read(self):
        ctx = self.context(files={".config/muse/auth.json": {"providers": {"meta": {"mechanism": "oauth"}}}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("TBH_CREDENTIAL_BACKEND=file", record["detail"])
        self.assertEqual(self.transport.requests, [])

    def test_inference_keys_are_not_device_logins(self):
        record = self.fetch(self.context(config={"accessToken": "LLM_dashboard"}))
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_login(self):
        ctx = self.context(files=AUTH, routes={KEY: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_inactive_subscription_and_missing_billing(self):
        for body in ({"is_subs_active": False, "subs_usage": None}, {"require_payment": True}):
            ctx = self.context(files=AUTH, routes={KEY: body})
            self.assertEqual(self.fetch(ctx)["state"], "forbidden", body)

    def test_malformed_quota_fails(self):
        bad = fixture("muse/key.json")
        bad["subs_usage"]["window"]["window_duration_mins"] = "300"
        for body in ({"is_subs_active": True, "subs_usage": "window"}, bad):
            ctx = self.context(files=AUTH, routes={KEY: body})
            self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_idle_login_without_a_team_keeps_the_plan(self):
        ctx = self.context(files=AUTH, routes={KEY: fixture("muse/key-idle.json")}, browser_cookie=COOKIE)
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertIn("Muse Code Power Usage", record["detail"])
        self.assertEqual(len(self.transport.requests), 1)

    def test_idle_login_reads_the_chosen_team_quota(self):
        ctx = self.context(
            config={"teamId": "424242424242", "cookie": COOKIE},
            files=AUTH,
            routes={KEY: fixture("muse/key-idle.json"), ME: fixture("muse/me.json"),
                    TEAMS: fixture("muse/teams.json"), QUOTA: fixture("muse/subscription-quota.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        five = self.window(record, "5h")
        self.assertEqual((five["usedPercentage"], five["resetAt"]), (0, None))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 15)
        # The device token never travels to dev.meta.ai; the browser session never travels to api.meta.ai.
        for request in self.transport.requests[1:]:
            self.assertNotIn("Authorization", request["headers"])
            self.assertEqual(request["headers"]["Cookie"], COOKIE)
        self.assertNotIn("Cookie", self.transport.requests[0]["headers"])

    def test_team_quota_requires_matching_account_and_plan(self):
        other = {"userId": "1", "email": "someone@example.com"}
        ctx = self.context(config={"teamId": "424242424242", "cookie": COOKIE}, files=AUTH,
                           routes={KEY: fixture("muse/key-idle.json"), ME: other})
        self.assertEqual(self.normalized(ctx)["windows"], [])

        quota = fixture("muse/subscription-quota.json")
        quota["subscription_quota"]["tier"] = "Muse Code Basic"
        ctx = self.context(config={"teamId": "424242424242", "cookie": COOKIE}, files=AUTH,
                           routes={KEY: fixture("muse/key-idle.json"), ME: fixture("muse/me.json"),
                                   TEAMS: fixture("muse/teams.json"), QUOTA: quota})
        self.assertEqual(self.normalized(ctx)["windows"], [])

    def test_blank_session_email_is_checked_by_membership(self):
        members = {"members": [{"user_id": 1, "email": "ada@example.com"}]}
        ctx = self.context(
            config={"teamId": "424242424242", "cookie": COOKIE}, files=AUTH,
            routes={KEY: fixture("muse/key-idle.json"), ME: {"userId": "1", "email": ""},
                    TEAMS: fixture("muse/teams.json"), MEMBERS: members,
                    QUOTA: fixture("muse/subscription-quota.json")},
        )
        self.assertEqual(self.window(self.normalized(ctx), "7d")["usedPercentage"], 15)


if __name__ == "__main__":
    unittest.main()
