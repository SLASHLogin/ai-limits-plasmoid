#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

ROOT = "https://management-api.x.ai/v1/billing/teams/team-1234"
BALANCE = f"GET {ROOT}/prepaid/balance"
PREVIEW = f"GET {ROOT}/postpaid/invoice/preview"
USAGE = f"POST {ROOT}/usage"
SETUP = {"apiKey": "xai-mgmt-secret", "teamId": "team-1234"}


class XAITest(ProviderTestCase):
    provider = "xai"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context(config={"teamId": "team-1234"})))

    def test_posted_and_live_credit_with_spend(self):
        ctx = self.context(config=SETUP, routes={
            BALANCE: fixture("xai/balance.json"),
            PREVIEW: fixture("xai/preview.json"),
            USAGE: fixture("xai/usage.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [
            {"id": "prepaid", "label": "Prepaid", "amount": 25.0, "currency": "USD"},
            {"id": "live", "label": "Live (est.)", "amount": 21.75, "currency": "USD"},
        ])
        self.assertEqual(record["detail"], "$1.76 last 30 days")
        query = json.loads(self.transport.requests[2]["body"])["analyticsRequest"]
        self.assertEqual(query["timeRange"]["startTime"], "2026-11-02 00:00:00")
        self.assertEqual(query["timeRange"]["endTime"], "2026-12-01 12:00:00")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer xai-mgmt-secret")
        self.assertNoSecrets(record, "xai-mgmt-secret")

    def test_environment_and_optional_reads_failing(self):
        ctx = self.context(
            env={"XAI_MANAGEMENT_API_KEY": "env-key", "XAI_TEAM_ID": "team-1234"},
            routes={BALANCE: fixture("xai/balance.json"), PREVIEW: (404, {}), USAGE: (500, "")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([item["label"] for item in record["balances"]], ["Prepaid"])
        self.assertNotIn("detail", record)

    def test_missing_team_and_unparseable_balance(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}))["state"], "error")
        ctx = self.context(config=SETUP, routes={BALANCE: {"total": {}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config=SETUP, routes={BALANCE: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
