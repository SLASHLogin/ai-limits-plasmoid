#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BY_ID = "GET https://app.devin.ai/api/org_example123/billing/quota/usage"
BY_SLUG = "GET https://app.devin.ai/api/org/example-team/billing/quota/usage"
BARE_SLUG = "GET https://app.devin.ai/api/example-team/billing/quota/usage"


class DevinTest(ProviderTestCase):
    provider = "devin"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"organization": "org_example123"})))

    def test_daily_weekly_and_extra_balance(self):
        ctx = self.context(config={"bearerToken": "Authorization: Bearer auth1_secret", "organization": "org_example123"},
                           routes={BY_ID: fixture("devin/quota-usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["1d", "7d"])
        self.assertEqual(self.window(record, "1d")["usedPercentage"], 12)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 42)
        self.assertTrue(self.window(record, "7d")["resetAt"].startswith("2026-12-06T08:00"))
        self.assertEqual(record["balances"], [{"id": "extra", "label": "Extra", "amount": 12.5, "currency": "USD"}])
        self.assertEqual(record["detail"], "Core Plus")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer auth1_secret")
        self.assertEqual(self.transport.header(0, "x-cog-org-id"), "org_example123")
        self.assertNoSecrets(record, "auth1_secret")

    def test_slug_from_url_tries_both_paths_and_hides_daily(self):
        body = fixture("devin/quota-usage.json")
        body["hide_daily_quota"] = True
        ctx = self.context(env={"DEVIN_BEARER_TOKEN": "tok", "DEVIN_ORG": "https://app.devin.ai/org/example-team/usage"},
                           routes={BY_SLUG: (404, ""), BARE_SLUG: body})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["7d"])
        self.assertIsNone(self.transport.header(0, "x-cog-org-id"))

    def test_nested_quota_shape(self):
        body = {"quota": {"daily": {"used": 30, "limit": 120, "resets_at": 1796083200},
                          "weekly": {"remaining_percent": 0.75}}}
        ctx = self.context(config={"bearerToken": "t", "organization": "org-1"},
                           routes={"GET https://app.devin.ai/api/org-1/billing/quota/usage": body})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "1d")["usedPercentage"], 25)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 25)

    def test_rejected_token_and_missing_organization(self):
        ctx = self.context(config={"bearerToken": "bad", "organization": "org_example123"}, routes={BY_ID: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"bearerToken": "t", "organization": "org_example123"},
                           routes={BY_ID: (403, {"detail": "No organizations found for auth1 user"})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("x-cog-org-id", record["detail"])
        ctx = self.context(config={"bearerToken": "t"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejects_invalid_or_traversal_organization(self):
        for bad in ("org_123/../../other?a=1", "https://app.devin.ai/org/..",
                    "https://evil.example/org/foo", "org_123\r\nX-Injected: 1"):
            ctx = self.context(config={"bearerToken": "t", "organization": bad})
            self.assertEqual(self.fetch(ctx)["state"], "error")
            self.assertEqual(self.transport.requests, [])


if __name__ == "__main__":
    unittest.main()
