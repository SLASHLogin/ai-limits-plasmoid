#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

LIMITS = "GET https://api.munito.ai/admin/v1/limits"
ORGANIZATION = "GET https://api.munito.ai/admin/v1/organization"


class MunitoTest(ProviderTestCase):
    provider = "munito"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_day_and_month_against_limits(self):
        ctx = self.context(config={"apiKey": "mk-secret"}, routes={LIMITS: fixture("munito/limits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Day", "Month"])
        day, month = self.window(record, "Day"), self.window(record, "Month")
        self.assertEqual((day["used"], day["limit"], day["currency"]), (4.25, 50, "USD"))
        self.assertEqual((month["used"], month["limit"]), (123.4, 1000))
        self.assertEqual(record["detail"], "Tier fixture-tier")
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer mk-secret")
        self.assertNoSecrets(record, "mk-secret", "Fixture Org")

    def test_tier_falls_back_to_the_organization(self):
        body = fixture("munito/limits.json")
        del body["usage_tier"]
        ctx = self.context(env={"MUNITO_ADMIN_KEY": "env"}, routes={LIMITS: body, ORGANIZATION: fixture("munito/organization.json")})
        self.assertEqual(self.fetch(ctx)["detail"], "Tier tier-2")

    def test_failed_organization_read_keeps_limits(self):
        body = fixture("munito/limits.json")
        del body["usage_tier"]
        ctx = self.context(config={"apiKey": "k"}, routes={LIMITS: body, ORGANIZATION: (500, {})})
        record = self.fetch(ctx)
        self.assertEqual(len(record["windows"]), 2)
        self.assertNotIn("detail", record)

    def test_periods_without_limits_report_spend(self):
        body = {"object": "spend_limits", "usage_tier": "t", "periods": [
            {"period": "day", "spent_usd": 2, "limit_usd": None},
            {"period": "month", "spent_usd": "12.75", "limit_usd": 0}]}
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={LIMITS: body}))
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$12.75 this month")

    def test_stopped_spending(self):
        body = {"usage_tier": "t", "periods": [
            {"period": "day", "spent_usd": 35, "limit_usd": 35, "stopped_until": "2026-12-02T00:00:00Z"}]}
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={LIMITS: body}))
        self.assertEqual(self.window(record, "Day")["remaining"], 0)
        self.assertEqual(record["detail"], "Spending stopped by a limit")

    def test_negative_amount_is_an_error(self):
        body = {"periods": [{"period": "day", "spent_usd": -1}]}
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={LIMITS: body}))["state"], "error")

    def test_rejected_and_inference_only_keys(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={LIMITS: (401, {})}))["state"], "unauthenticated")
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={LIMITS: (403, {})}))["state"], "forbidden")


if __name__ == "__main__":
    unittest.main()
