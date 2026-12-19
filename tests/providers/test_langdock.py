#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://app.langdock.com/api/trpc/usageSettings.getPersonalUsage"


class LangdockTest(ProviderTestCase):
    provider = "langdock"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_session_and_weekly_percentages(self):
        ctx = self.context(config={"cookie": "auth_token=auth-secret; ld_pref=1"},
                           routes={USAGE: fixture("langdock/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 37.5)
        self.assertTrue(self.window(record, "5h")["resetAt"].startswith("2026-12-01T14:00"))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 61)
        self.assertIn("input=", self.transport.requests[0]["url"])
        self.assertNoSecrets(record, "auth-secret")

    def test_disabled_session_limit_hides_the_session_window(self):
        data = fixture("langdock/usage.json")
        data[0]["result"]["data"]["json"]["planUsage"]["sessionUsageLimitsEnabled"] = False
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie="auth_token=b",
                           routes={USAGE: data})
        self.assertEqual([w["label"] for w in self.normalized(ctx)["windows"]], ["7d"])

    def test_no_included_limits(self):
        body = [{"result": {"data": {"json": {"hasIncludedUsageLimits": False, "planUsage": None}}}}]
        ctx = self.context(config={"cookie": "auth_token=a"}, routes={USAGE: body})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "No included usage limits")

    def test_trpc_unauthorized(self):
        ctx = self.context(config={"cookie": "auth_token=old"}, routes={USAGE: fixture("langdock/unauthorized.json")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_cookie_without_auth_token_is_ignored(self):
        self.assertIsNone(self.fetch(self.context(config={"cookie": "ld_pref=1"})))


if __name__ == "__main__":
    unittest.main()
