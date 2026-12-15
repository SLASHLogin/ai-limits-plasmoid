#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

KEY = "GET https://openrouter.ai/api/v1/key"
CREDITS = "GET https://openrouter.ai/api/v1/credits"


class OpenRouterTest(ProviderTestCase):
    provider = "openrouter"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_capped_key_and_credit_balance(self):
        ctx = self.context(
            config={"apiKey": "sk-or-secret"},
            routes={KEY: fixture("openrouter/key.json"), CREDITS: fixture("openrouter/credits.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["remaining"], month["limit"], month["currency"]), (74.5, 100, "USD"))
        # Monthly caps reset at midnight UTC on the 1st.
        self.assertEqual(month["resetAt"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(month["period"], "month")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 37.75, "currency": "USD"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-or-secret")
        self.assertNoSecrets(record, "sk-or-secret")

    def test_environment_key_and_uncapped_key(self):
        key = fixture("openrouter/key.json")
        key["data"]["limit"] = None
        ctx = self.context(
            env={"OPENROUTER_API_KEY": "sk-env"},
            routes={KEY: key, CREDITS: fixture("openrouter/credits.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 37.75)
        self.assertEqual(record["detail"], "$25.50 this month")

    def test_daily_cap_resets_at_utc_midnight_and_weekly_has_no_guess(self):
        key = fixture("openrouter/key.json")
        key["data"]["limit_reset"] = "daily"
        ctx = self.context(config={"apiKey": "k"}, routes={KEY: key, CREDITS: (500, {})})
        day = self.window(self.normalized(ctx), "Day")
        self.assertEqual((day["resetAt"], day["windowMinutes"]), ("2026-12-02T00:00:00+00:00", 1440))
        key["data"]["limit_reset"] = "weekly"
        ctx = self.context(config={"apiKey": "k"}, routes={KEY: key, CREDITS: (500, {})})
        self.assertIsNone(self.window(self.normalized(ctx), "Week")["resetAt"])

    def test_a_plain_http_override_fails_closed(self):
        ctx = self.context(config={"apiKey": "sk-or-secret", "apiUrl": "http://proxy.lan/api/v1"})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={KEY: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
