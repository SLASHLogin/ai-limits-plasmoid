#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "POST https://www.codebuff.com/api/v1/usage"
SUBSCRIPTION = "GET https://www.codebuff.com/api/user/subscription"
CREDENTIALS = ".config/manicode/credentials.json"


class CodebuffTest(ProviderTestCase):
    provider = "codebuff"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_reads_credits_only(self):
        ctx = self.context(config={"apiKey": "cb-secret"}, routes={USAGE: fixture("codebuff/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (1250, 5000, 3750))
        self.assertTrue(credits["resetAt"].startswith("2026-12-15"))
        self.assertEqual(len(record["windows"]), 1)
        self.assertEqual(record["detail"], "auto top-up")
        self.assertEqual(json.loads(self.transport.requests[0]["body"]), {"fingerprintId": "codexbar-usage"})
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cb-secret")
        self.assertNoSecrets(record, "cb-secret")

    def test_cli_login_adds_weekly_limit_and_tier(self):
        ctx = self.context(
            files={CREDENTIALS: {"default": {"authToken": "session-tok", "email": "someone@example.invalid"}}},
            routes={USAGE: fixture("codebuff/usage.json"), SUBSCRIPTION: fixture("codebuff/subscription.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits", "7d"])
        weekly = self.window(record, "7d")
        self.assertEqual((weekly["used"], weekly["limit"]), (2100, 7000))
        self.assertEqual(record["detail"], "Pro · auto top-up")
        self.assertNoSecrets(record, "session-tok", "someone@example.invalid")

    def test_balance_without_quota(self):
        ctx = self.context(env={"CODEBUFF_API_KEY": "k"}, routes={USAGE: {"remainingBalance": "88"}})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 88)

    def test_rejected_session(self):
        ctx = self.context(files={CREDENTIALS: {"authToken": "old"}}, routes={USAGE: (401, {})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("codebuff login", record["detail"])

    def test_failed_subscription_keeps_credits(self):
        ctx = self.context(files={CREDENTIALS: {"authToken": "tok"}},
                           routes={USAGE: fixture("codebuff/usage.json"), SUBSCRIPTION: (500, "")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits"])


if __name__ == "__main__":
    unittest.main()
