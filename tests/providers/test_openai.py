#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

COSTS = "GET https://api.openai.com/v1/organization/costs"
PAGE2 = COSTS + "?start_time=1796083200&bucket_width=1d&limit=31&page=page_AAAA"
GRANTS = "GET https://api.openai.com/v1/dashboard/billing/credit_grants"


class OpenAITest(ProviderTestCase):
    provider = "openai"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_month_to_date_spend_across_pages(self):
        ctx = self.context(
            config={"apiKey": "sk-admin-secret"},
            routes={COSTS: fixture("openai/costs.json"), PAGE2: fixture("openai/costs-page2.json")},
        )
        record = self.normalized(ctx)
        # Spend without a reported budget: a detail, never a window.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$12.30 this month")
        self.assertEqual(len(self.transport.requests), 2)
        self.assertIn("start_time=1796083200", self.transport.requests[0]["url"])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-admin-secret")
        self.assertNoSecrets(record, "sk-admin-secret")

    def test_project_scope_is_sent_and_shown(self):
        costs = fixture("openai/costs-page2.json")
        ctx = self.context(env={"OPENAI_ADMIN_KEY": "sk-admin-env", "OPENAI_PROJECT_ID": "proj_demo"},
                           routes={COSTS: costs})
        record = self.fetch(ctx)
        self.assertEqual(record["detail"], "$6.67 this month · proj_demo")
        self.assertIn("project_ids=proj_demo", self.transport.requests[0]["url"])

    def test_legacy_key_falls_back_to_credit_grants(self):
        ctx = self.context(
            env={"OPENAI_API_KEY": "sk-legacy", "OPENAI_ORG_ID": "org-demo"},
            routes={COSTS: (403, {"error": {"message": "insufficient permissions"}}),
                    GRANTS: fixture("openai/credit_grants.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["currency"]), (12.5, 50.0, "USD"))
        self.assertTrue(credits["resetAt"].startswith("2027-01-01T00:00:00"))
        self.assertEqual(record["detail"], "$37.50 available")
        self.assertEqual(self.transport.header(1, "OpenAI-Organization"), "org-demo")

    def test_project_scoped_admin_key_does_not_fall_back(self):
        ctx = self.context(
            config={"apiKey": "sk-admin", "projectId": "proj_demo"},
            routes={COSTS: (500, "")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertEqual(len(self.transport.requests), 1)

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={COSTS: (401, {}), GRANTS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_server_error_keeps_the_costs_failure_when_fallback_fails(self):
        ctx = self.context(config={"apiKey": "sk-admin"}, routes={COSTS: (503, ""), GRANTS: (404, "")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("HTTP 503", record["detail"])


if __name__ == "__main__":
    unittest.main()
