#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

ALPHA_CREDITS = "GET https://api.commandcode.ai/alpha/billing/credits"
ALPHA_SUBS = "GET https://api.commandcode.ai/alpha/billing/subscriptions"
WEB_CREDITS = "GET https://api.commandcode.ai/internal/billing/credits"
WEB_SUBS = "GET https://api.commandcode.ai/internal/billing/subscriptions"


class CommandCodeTest(ProviderTestCase):
    provider = "commandcode"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_reads_rolling_and_monthly(self):
        ctx = self.context(
            env={"COMMAND_CODE_API_KEY": "user_secret"},
            routes={ALPHA_CREDITS: fixture("commandcode/credits.json"),
                    ALPHA_SUBS: fixture("commandcode/subscription.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 25)
        self.assertTrue(self.window(record, "5h")["resetAt"].startswith("2026-12-01T16:00"))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 40)
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (3.5, 10, "USD"))
        self.assertTrue(month["resetAt"].startswith("2026-12-20T07:00"))
        self.assertEqual(record["balances"][0]["amount"], 2)
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer user_secret")
        self.assertNoSecrets(record, "user_secret")

    def test_plan_catalog_sizes_grant_when_missing(self):
        credits = fixture("commandcode/credits.json")
        del credits["credits"]["monthlyCreditsGranted"]
        ctx = self.context(config={"apiKey": "user_k"},
                           routes={ALPHA_CREDITS: credits, ALPHA_SUBS: fixture("commandcode/subscription.json")})
        month = self.window(self.normalized(ctx), "Month")
        self.assertEqual((month["used"], month["limit"]), (73.5, 80))

    def test_unknown_grant_shows_remaining_as_balance(self):
        credits = fixture("commandcode/credits.json")
        del credits["credits"]["monthlyCreditsGranted"]
        ctx = self.context(config={"apiKey": "user_k"}, routes={ALPHA_CREDITS: credits, ALPHA_SUBS: (504, "")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual([(b["label"], b["amount"]) for b in record["balances"]], [("Month", 6.5), ("Credits", 2)])

    def test_bare_session_token_uses_internal_routes(self):
        ctx = self.context(
            config={"cookie": "tok-secret"},
            routes={WEB_CREDITS: fixture("commandcode/credits.json"), WEB_SUBS: {"success": True, "data": None}},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Cookie"), "__Secure-commandcode_prod_.session_token=tok-secret")
        self.assertEqual(self.transport.header(0, "Origin"), "https://commandcode.ai")
        self.assertNoSecrets(record, "tok-secret")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={ALPHA_CREDITS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_used_in_rolling_window_does_not_invent_zero(self):
        payload = {
            "credits": {"monthlyCredits": 5},
            "windowLimits": {"fiveHour": {"cap": 100}, "weekly": {"cap": 200}},
        }
        ctx = self.context(config={"apiKey": "k"},
                           routes={ALPHA_CREDITS: payload, ALPHA_SUBS: {"success": True, "data": None}})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
