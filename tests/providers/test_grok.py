#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BILLING = "GET https://cli-chat-proxy.grok.com/v1/billing?format=credits"
SETTINGS = "GET https://cli-chat-proxy.grok.com/v1/settings"
USAGE = "grok usage --json"
AUTH = ".grok/auth.json"


class GrokTest(ProviderTestCase):
    provider = "grok"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_login_token_or_cli(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_weekly_credits_balance_and_plan_from_auth_file(self):
        ctx = self.context(
            files={AUTH: fixture("grok/auth.json")},
            routes={BILLING: fixture("grok/billing.json"), SETTINGS: fixture("grok/settings.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        week = self.window(record, "7d")
        self.assertEqual(week["usedPercentage"], 37.5)
        self.assertTrue(week["resetAt"].startswith("2026-12-04T00:00:00"))
        self.assertEqual(record["balances"], [{"id": "prepaid", "label": "Prepaid", "amount": 14.46, "currency": "USD"}])
        self.assertEqual(record["detail"], "SuperGrok Heavy")
        # The SuperGrok OIDC entry wins over the legacy session.
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer oidc-test-token")
        self.assertEqual(self.transport.header(0, "x-xai-token-auth"), "xai-grok-cli")
        self.assertNoSecrets(record, "oidc-test-token", "legacy-session-token", "user@example.invalid", "team-test")

    def test_grok_home_and_oidc_plan_when_settings_fail(self):
        ctx = self.context(
            files={"custom/auth.json": fixture("grok/auth.json")},
            routes={BILLING: fixture("grok/billing.json"), SETTINGS: (500, "")},
        )
        ctx.env = {"GROK_HOME": str(ctx.home / "custom")}
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "SuperGrok")

    def test_pasted_token_monthly_on_demand_ratio_and_empty_wallet(self):
        ctx = self.context(
            env={"GROK_OAUTH_TOKEN": "Bearer pasted-token"},
            routes={BILLING: fixture("grok/billing-monthly-ondemand.json"), SETTINGS: (200, {})},
        )
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual(month["usedPercentage"], 25.0)
        self.assertEqual(record["balances"][0]["amount"], 0)
        self.assertEqual(record["detail"], "SuperGrok Heavy")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer pasted-token")

    def test_management_key_is_not_a_bearer(self):
        ctx = self.context(config={"token": "xai-management-key"})
        self.assertIsNone(self.fetch(ctx))

    def test_rejected_token_without_cli(self):
        ctx = self.context(config={"token": "bad-token"}, routes={BILLING: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_token_falls_back_to_usage_command(self):
        ctx = self.context(
            files={AUTH: fixture("grok/auth.json")},
            routes={BILLING: (403, {"error": "forbidden"})},
            commands={USAGE: fixture("grok/usage-command.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        week = self.window(record, "7d")
        self.assertEqual(week["usedPercentage"], 68.31)
        self.assertTrue(week["resetAt"].startswith("2026-12-08T01:56:22"))
        self.assertEqual(record["detail"], "SuperGrok")

    def test_expired_login_uses_cli_or_asks_to_sign_in(self):
        auth = fixture("grok/auth.json")
        auth["https://auth.x.ai::client-test"]["expires_at"] = "2026-11-01T00:00:00Z"
        del auth["https://accounts.x.ai/sign-in"]
        ctx = self.context(files={AUTH: auth})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

        ctx = self.context(files={AUTH: auth}, commands={USAGE: fixture("grok/usage-command.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.requests, [])

    def test_partial_cli_answer_is_refused(self):
        usage = fixture("grok/usage-command.json")
        usage["partialFailure"] = "stale"
        ctx = self.context(commands={USAGE: usage})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_monthly_cli_period_labelled_by_reset(self):
        ctx = self.context(commands={USAGE: {"status": "ok", "period": "monthly", "usedPercent": 23,
                                             "resetsAt": "2026-12-29T00:00:00Z", "partialFailure": None}})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 23.0)

    def test_period_only_answer_is_not_zero_usage(self):
        ctx = self.context(
            config={"token": "tok"},
            routes={BILLING: {"config": {"currentPeriod": {"start": "2026-11-27T00:00:00Z", "end": "2026-12-04T00:00:00Z"}}}},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertNotIn("windows", record)


if __name__ == "__main__":
    unittest.main()
