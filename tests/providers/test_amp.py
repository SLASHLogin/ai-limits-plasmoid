#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

API = "POST https://ampcode.com/api/internal?userDisplayBalanceInfo"
SETTINGS = "GET https://ampcode.com/settings"


class AmpTest(ProviderTestCase):
    provider = "amp"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_cli_tier_allowances_and_credits(self):
        ctx = self.context(commands={"amp usage": fixture("amp/usage-tier.txt")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Agent", "Orb", "Free"])
        agent = self.window(record, "Agent")
        self.assertEqual((agent["remaining"], agent["limit"], agent["currency"]), (18.57, 20, "USD"))
        self.assertTrue(agent["resetAt"].startswith("2026-12-13T00:00"))
        orb = self.window(record, "Orb")
        self.assertEqual((orb["remaining"], orb["limit"]), (732.8, 750))
        free = self.window(record, "Free")
        self.assertEqual(free["usedPercentage"], 39)
        # 8 PM New York on 1 Dec 2026 (EST) is 01:00 UTC on 2 Dec.
        self.assertTrue(free["resetAt"].startswith("2026-12-02T01:00"))
        self.assertEqual([(b["label"], b["amount"]) for b in record["balances"]],
                         [("Credits", 20), ("Workspace example", 5.33)])
        self.assertEqual(record["detail"], "Megawatt")
        self.assertNoSecrets(record, "someone@example.invalid")

    def test_api_token_legacy_subscription_and_dollar_free_tier(self):
        body = {"ok": True, "result": {"displayText": fixture("amp/usage-free.txt")}}
        ctx = self.context(config={"apiKey": "amp-secret"}, routes={API: body})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Other", "Orb", "Free"])
        self.assertEqual(self.window(record, "Other")["usedPercentage"], 32)
        self.assertEqual(self.window(record, "Orb")["usedPercentage"], 3)
        free = self.window(record, "Free")
        self.assertEqual((free["used"], free["limit"]), (4, 10))
        self.assertTrue(free["resetAt"].startswith("2026-12-01T20:00"))
        self.assertTrue(self.window(record, "Other")["resetAt"].startswith("2026-12-06T12:00"))
        self.assertEqual(json.loads(self.transport.requests[0]["body"]),
                         {"method": "userDisplayBalanceInfo", "params": {}})
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer amp-secret")
        self.assertNoSecrets(record, "amp-secret")

    def test_signed_out_cli_falls_back_to_token(self):
        body = {"ok": True, "result": {"displayText": fixture("amp/usage-free.txt")}}
        ctx = self.context(commands={"amp usage": "Please log in with `amp login`."},
                           env={"AMP_API_KEY": "tok"}, routes={API: body})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        ctx = self.context(commands={"amp usage": "Please log in with `amp login`."})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_token(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={API: {"ok": False, "error": {"code": "auth-required"}}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "bad"}, routes={API: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_enterprise_workspace_only(self):
        text = "Signed in as a@example.invalid\nWorkspace example: usage paid by your enterprise - https://x\n"
        ctx = self.context(commands={"amp usage": text})
        record = self.fetch(ctx)
        self.assertEqual(record["detail"], "Enterprise")

    def test_settings_page_cookie(self):
        ctx = self.context(config={"cookie": "session=amp-cookie"}, routes={SETTINGS: fixture("amp/settings.html")})
        record = self.normalized(ctx)
        free = self.window(record, "Free")
        self.assertAlmostEqual(free["usedPercentage"], 33.85)
        self.assertEqual(self.transport.header(0, "Cookie"), "session=amp-cookie")
        self.assertNoSecrets(record, "amp-cookie")

    def test_settings_page_ignores_zero_quota(self):
        html = 'freeTierUsage:{quota:0,used:0,hourlyReplenishment:1}'
        ctx = self.context(config={"cookie": "session=amp-cookie"}, routes={SETTINGS: html})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
