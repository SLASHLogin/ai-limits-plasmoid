#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.gitkraken.dev/v1/ai-tasks/usage"


class GitKrakenTest(ProviderTestCase):
    provider = "gitkraken"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_token(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_personal_and_pool_weekly_credits(self):
        ctx = self.context(config={"apiKey": "gk-secret", "orgId": "org-fixture"}, routes={USAGE: fixture("gitkraken/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["7d", "Org 7d"])
        personal, pool = self.window(record, "7d"), self.window(record, "Org 7d")
        self.assertEqual((personal["used"], personal["limit"]), (12500, 400000))
        self.assertEqual((pool["used"], pool["limit"]), (20000, 100000))
        self.assertTrue(personal["resetAt"].startswith("2026-12-06T00:00:00"))
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer gk-secret")
        self.assertEqual(self.transport.header(0, "gk-org-id"), "org-fixture")
        self.assertNoSecrets(record, "gk-secret")

    def test_unlimited_personal_without_organization(self):
        body = {"data": {"used": 42, "limit": -1, "resetsOn": "2026-12-06T00:00:00+02:00"}}
        ctx = self.context(env={"GITKRAKEN_API_TOKEN": "env"}, routes={USAGE: body})
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "42 credits used · Unlimited")
        self.assertIsNone(self.transport.header(0, "gk-org-id"))

    def test_malformed_reset_fails_closed(self):
        body = {"data": {"used": 1, "limit": 100, "resetsOn": "2026-12-06"}}
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={USAGE: body}))["state"], "error")

    def test_token_with_spaces_is_refused_locally(self):
        record = self.fetch(self.context(config={"apiKey": "Bearer abc"}))
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_token(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={USAGE: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
