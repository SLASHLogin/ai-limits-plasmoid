#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://clawrouter.openclaw.ai/v1/usage"


class ClawRouterTest(ProviderTestCase):
    provider = "clawrouter"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_monthly_budget(self):
        ctx = self.context(config={"apiKey": "cr-secret"}, routes={USAGE: fixture("clawrouter/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["remaining"], month["currency"]), (6.25, 25.0, 18.75, "USD"))
        self.assertTrue(month["resetAt"].startswith("2027-01-01T00:00"))
        self.assertEqual(record["detail"], "1,234 requests")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cr-secret")
        self.assertNoSecrets(record, "cr-secret")

    def test_unmetered_policy_on_another_deployment(self):
        usage = fixture("clawrouter/usage.json")
        usage["budget"].update(configured=False, limitMicros=None, spentMicros=None, remainingMicros=None)
        ctx = self.context(env={"CLAWROUTER_API_KEY": "k", "CLAWROUTER_BASE_URL": "router.example.test/v1"},
                           routes={"GET https://router.example.test/v1/usage": usage})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Unmetered · 1,234 requests · $6.25 this month")

    def test_http_override_is_refused(self):
        record = self.fetch(self.context(config={"apiKey": "k", "baseUrl": "http://127.0.0.1:8080"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={USAGE: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
