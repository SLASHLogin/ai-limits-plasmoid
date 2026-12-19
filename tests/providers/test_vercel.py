#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CREDITS = "GET https://ai-gateway.vercel.sh/v1/credits"
USER = "GET https://api.vercel.com/v2/user"
LIST = "https://api.vercel.com/ai-gateway/budgets/list"
PAGE1 = f"GET {LIST}?teamId=team_fixture&scopeType=user&limit=200"
PAGE2 = f"GET {LIST}?teamId=team_fixture&scopeType=user&limit=200&cursor=page-2"


class VercelTest(ProviderTestCase):
    provider = "vercel"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_credentials(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_team_credits(self):
        ctx = self.context(config={"apiKey": "vck-secret"}, routes={CREDITS: fixture("vercel/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 84.25, "currency": "USD"}])
        self.assertEqual(record["detail"], "$415.75 spent in total")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer vck-secret")
        self.assertNoSecrets(record, "vck-secret")

    def test_personal_budget_replaces_credits(self):
        ctx = self.context(
            config={"apiKey": "vck", "accessToken": "vercel-token", "teamId": "team_fixture"},
            routes={USER: fixture("vercel/user.json"), PAGE1: fixture("vercel/budgets_page1.json"),
                    PAGE2: fixture("vercel/budgets_page2.json")},
        )
        record = self.normalized(ctx)
        week = self.window(record, "7d")
        self.assertEqual((week["used"], week["limit"], week["currency"]), (30, 120, "USD"))
        # FIXED_NOW is Tuesday 2026-12-01; the week resets on Monday.
        self.assertTrue(week["resetAt"].startswith("2026-12-07T00:00"))
        self.assertTrue(all("ai-gateway.vercel.sh" not in item["url"] for item in self.transport.requests))
        self.assertNoSecrets(record, "vercel-token", "fixture@example.invalid")

    def test_default_budget_and_monthly_reset(self):
        page = fixture("vercel/budgets_page1.json")
        del page["nextCursor"]
        ctx = self.context(env={"VERCEL_ACCESS_TOKEN": "t", "VERCEL_TEAM_ID": "team_fixture"},
                           routes={USER: fixture("vercel/user.json"), PAGE1: page})
        month = self.window(self.normalized(ctx), "Month")
        self.assertEqual((month["used"], month["limit"]), (5, 50))
        self.assertTrue(month["resetAt"].startswith("2027-01-01"))

    def test_no_personal_budget(self):
        ctx = self.context(config={"accessToken": "t", "teamId": "team_fixture"},
                           routes={USER: fixture("vercel/user.json"), PAGE1: {"budgets": []}})
        self.assertEqual(self.normalized(ctx)["detail"], "No personal budget configured")

    def test_token_without_team(self):
        record = self.fetch(self.context(config={"accessToken": "t"}))
        self.assertEqual(record["state"], "error")
        self.assertIn("teamId", record["detail"])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={CREDITS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
