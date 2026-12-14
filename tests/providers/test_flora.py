#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://app.flora.ai/api/v1/workspaces/ws_fixture123/usage"
CONFIG = {"apiKey": "ak_secret", "workspaceId": "ws_fixture123"}


class FloraTest(ProviderTestCase):
    provider = "flora"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_workspace_id_is_required_and_checked(self):
        self.assertIn("workspaceId", self.fetch(self.context(config={"apiKey": "ak"}))["detail"])
        record = self.fetch(self.context(config={"apiKey": "ak", "workspaceId": "../x"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_workspace_balance_and_month_spend(self):
        ctx = self.context(config=CONFIG, routes={USAGE: fixture("flora/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "available", "label": "Available", "amount": 128.4, "currency": "USD"}])
        self.assertEqual(record["detail"], "$12.50 this month")
        self.assertEqual(self.transport.requests[0]["url"], USAGE.split(" ")[1] + "?start_date=2026-12-01&end_date=2026-12-01")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ak_secret")
        self.assertNoSecrets(record, "ak_secret")

    def test_caller_scope_with_spend_unavailable(self):
        body = {"currency": "EUR", "balance_scope": "caller", "available_cost": 7.25,
                "member_limit": {"limit_cost": 20, "period": "month"},
                "spend": {"status": "unavailable", "reason": "permission_missing"}}
        env = {"FLORA_API_KEY": "ak_env", "FLORA_WORKSPACE_ID": "ws_fixture123"}
        record = self.fetch(self.context(env=env, routes={USAGE: body}))
        self.assertEqual(record["balances"], [{"id": "available", "label": "Your allowance", "amount": 7.25, "currency": "EUR"}])
        self.assertEqual(record["detail"], "Spend: needs billing permission")

    def test_missing_balance_is_an_error(self):
        record = self.fetch(self.context(config=CONFIG, routes={USAGE: {"currency": "USD"}}))
        self.assertEqual(record["state"], "error")

    def test_rejected_and_unpermitted_keys(self):
        self.assertEqual(self.fetch(self.context(config=CONFIG, routes={USAGE: (401, {})}))["state"], "unauthenticated")
        self.assertEqual(self.fetch(self.context(config=CONFIG, routes={USAGE: (403, {})}))["state"], "forbidden")


if __name__ == "__main__":
    unittest.main()
