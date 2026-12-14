#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "GET https://platform.claude.com/api/organizations"
CHAT = "11111111-1111-1111-1111-111111111111"
API = "22222222-2222-2222-2222-222222222222"
CREDITS = f"{BASE}/{API}/prepaid/credits"
SPEND = f"{BASE}/{API}/current_spend"
COOKIE = "sessionKey=sk-ant-sid-secret; anthropic-device-id=x"


class ClaudePlatformTest(ProviderTestCase):
    provider = "claudeplatform"

    def routes(self, **overrides):
        routes = {
            BASE: fixture("claudeplatform/organizations.json"),
            CREDITS: fixture("claudeplatform/credits.json"),
            SPEND: fixture("claudeplatform/spend.json"),
        }
        routes.update(overrides)
        return routes

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "anthropic-device-id=x"})))

    def test_balance_grants_and_spend(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["API credit", "Purchased"])
        api = self.window(record, "API credit")
        self.assertEqual((api["remaining"], api["limit"], api["currency"]), (124.75, 200, "USD"))
        self.assertIsNone(api["resetAt"])
        # The soonest purchased grant is exhausted, so the next one with credit is shown.
        purchased = self.window(record, "Purchased")
        self.assertEqual((purchased["remaining"], purchased["limit"]), (200, 250))
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 324.75, "currency": "USD"}])
        self.assertEqual(record["detail"], "$18.34 this month")
        # The chat organization is never asked for billing.
        self.assertNotIn(CHAT, " ".join(r["url"] for r in self.transport.requests))
        self.assertNoSecrets(record, "sk-ant-sid-secret", "Example API Org")

    def test_denied_organization_moves_to_the_next(self):
        organizations = [
            {"uuid": "33333333-3333-3333-3333-333333333333", "capabilities": ["api"]},
            {"uuid": API, "capabilities": ["api"]},
        ]
        denied = f"{BASE}/33333333-3333-3333-3333-333333333333/prepaid/credits"
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{BASE: organizations, denied: (403, "")}))
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], 324.75)

    def test_exponent_and_optional_spend(self):
        credits = {"amount": 123456, "currency": "USD", "balance": {"credits": {"exponent": 3}}}
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{CREDITS: credits, SPEND: (401, "")}))
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 123.456)
        self.assertEqual(record["detail"], "Spend unavailable")

    def test_rejected_session(self):
        for status in (401, 403):
            ctx = self.context(config={"cookie": COOKIE}, routes={BASE: (status, "")})
            self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_no_api_organization(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={BASE: [{"uuid": CHAT, "capabilities": ["chat"]}]})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_malformed_balance_is_an_error(self):
        ctx = self.context(config={"cookie": COOKIE}, routes=self.routes(**{CREDITS: {"amount": "12"}}))
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
