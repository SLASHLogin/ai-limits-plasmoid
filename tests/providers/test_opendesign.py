#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CURRENT = "GET https://amr-api.open-design.ai/api/v1/workspaces/current"
USAGE = "GET https://amr-api.open-design.ai/api/v1/workspaces/workspace-fixture/billing/coding-plan-usage"
COOKIE = "__Secure-better-auth.session_token=session-secret"


class OpenDesignTest(ProviderTestCase):
    provider = "opendesign"

    def usage(self, windows=None, **fields):
        payload = fixture("opendesign/usage.json")
        if windows is not None:
            payload["windows"] = windows
        payload.update(fields)
        return payload

    def ctx(self, usage=None):
        return self.context(config={"cookie": COOKIE},
                            routes={CURRENT: fixture("opendesign/current.json"), USAGE: usage or self.usage()})

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_five_hour_and_weekly_windows(self):
        ctx = self.ctx()
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        session = self.window(record, "5h")
        self.assertEqual(session["usedPercentage"], 1.0)
        self.assertTrue(session["resetAt"].startswith("2026-12-01T14:29:30"))
        self.assertAlmostEqual(self.window(record, "7d")["usedPercentage"], 6.967, places=3)
        self.assertEqual(record["detail"], "Go")
        self.assertEqual(self.transport.header(1, "X-Vela-Workspace-Id"), "workspace-fixture")
        self.assertNoSecrets(record, "session-secret", "Synthetic workspace")

    def test_measured_zero_stays_zero(self):
        record = self.fetch(self.ctx(self.usage([{"durationSeconds": 18000, "usedCredits": "0", "limitCredits": "50000"}])))
        self.assertEqual(record["windows"][0]["used_percentage"], 0.0)

    def test_malformed_windows_fail(self):
        for windows in (
            [{"durationSeconds": 18000, "usedCredits": "invalid", "limitCredits": "50000"}],
            [{"durationSeconds": 18000, "usedCredits": "0", "limitCredits": "0"}],
            [{"durationSeconds": 18000, "usedCredits": "1", "limitCredits": "9"}] * 2,
        ):
            self.assertEqual(self.fetch(self.ctx(self.usage(windows)))["state"], "error", windows)
        self.assertEqual(self.fetch(self.ctx(self.usage(workspaceId="other")))["state"], "error")

    def test_ineligible_or_unknown_windows_are_unavailable(self):
        self.assertEqual(self.fetch(self.ctx(self.usage(eligible=False)))["state"], "error")
        self.assertEqual(self.fetch(self.ctx(self.usage([{"durationSeconds": 60, "usedCredits": "1", "limitCredits": "2"}])))["state"], "error")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CURRENT: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_denied_billing(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CURRENT: fixture("opendesign/current.json"), USAGE: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")


if __name__ == "__main__":
    unittest.main()
