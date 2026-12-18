#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

SPACES = "POST https://app.notion.com/api/v3/getSpaces"
STATUS = "POST https://app.notion.com/api/v3/getCreditRateLimitStatus"
ELIGIBILITY = "POST https://app.notion.com/api/v3/getAIUsageEligibilityV2"
BUSINESS = "11111111-2222-3333-4444-555555555555"


class NotionTest(ProviderTestCase):
    provider = "notion"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_personal_allowances_and_workspace_credits(self):
        ctx = self.context(
            config={"cookie": "token-secret"},
            routes={SPACES: fixture("notion/spaces.json"), STATUS: fixture("notion/rate-limit-personal.json"),
                    ELIGIBILITY: fixture("notion/eligibility.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        standard = self.window(record, "Standard")
        self.assertEqual((standard["used"], standard["limit"]), (134.5, 1500))
        self.assertTrue(standard["resetAt"].startswith("2027-01-01T00:00"))
        self.assertEqual(self.window(record, "Select")["usedPercentage"], 12)
        self.assertEqual(record["balances"][0]["amount"], 2500)
        self.assertEqual(record["detail"], "Business")
        self.assertEqual(self.transport.header(0, "Cookie"), "token_v2=token-secret")
        # The Business workspace is chosen over the free personal one.
        self.assertEqual(json.loads(self.transport.requests[1]["body"]), {"spaceId": BUSINESS})
        self.assertNoSecrets(record, "token-secret", "person@example.test")

    def test_legacy_rolling_and_monthly_windows(self):
        ctx = self.context(
            config={"cookie": "token_v2=t; notion_browser_id=x"},
            routes={SPACES: fixture("notion/spaces.json"), STATUS: fixture("notion/rate-limit-legacy.json"),
                    ELIGIBILITY: (404, "")},
        )
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["6h", "Month"])
        rolling = self.window(record, "6h")
        self.assertEqual((rolling["used"], rolling["limit"]), (42.5, 100))
        self.assertTrue(rolling["resetAt"].startswith("2026-12-01T15:30"))
        self.assertEqual(record["balances"], [])

    def test_pinned_workspace(self):
        ctx = self.context(
            config={"cookie": "t", "workspaceId": "66666666777788889999AAAAAAAAAAAA"},
            routes={SPACES: fixture("notion/spaces.json"), STATUS: fixture("notion/rate-limit-legacy.json"),
                    ELIGIBILITY: (404, "")},
        )
        self.assertEqual(self.normalized(ctx)["detail"], "Free")

    def test_not_applicable_workspace(self):
        ctx = self.context(
            config={"cookie": "t"},
            routes={SPACES: fixture("notion/spaces.json"), STATUS: {"status": "not_applicable"}},
        )
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_token(self):
        ctx = self.context(config={"cookie": "old"}, routes={SPACES: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
