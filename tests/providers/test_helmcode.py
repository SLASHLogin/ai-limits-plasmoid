#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CLOUD = "https://cloud-api.helmcode.com/api"
NAN = "https://cloud-api.nan.builders/api"


class HelmcodeTest(ProviderTestCase):
    provider = "helmcode"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_token_quotas_with_premium_and_prepaid(self):
        ctx = self.context(
            config={"cookie": "hc_session=cookie-secret"},
            routes={
                f"GET {CLOUD}/usage/credits": (404, {}),
                f"GET {CLOUD}/usage/quota": fixture("helmcode/quota.json"),
                f"GET {CLOUD}/billing": fixture("helmcode/billing-premium.json"),
                f"GET {CLOUD}/billing/credits": fixture("helmcode/prepaid.json"),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["helm-monthly", "helm-rolling 4h", "helm-monthly-b"])
        monthly = self.window(record, "helm-monthly")
        self.assertEqual((monthly["used"], monthly["limit"]), (500000000, 2000000000))
        # A model without periodEnd resets on the first of the following month.
        self.assertTrue(self.window(record, "helm-monthly-b")["resetAt"].startswith("2026-12-01T00:00"))
        self.assertEqual(record["balances"], [{"id": "prepaid", "label": "Prepaid", "amount": 12.5, "currency": "EUR"}])
        self.assertEqual(record["detail"], "Helmcode Cloud")
        self.assertEqual(self.transport.header(0, "Origin"), "https://cloud.helmcode.com")
        self.assertNoSecrets(record, "cookie-secret")

    def test_rolling_tiers_need_premium(self):
        ctx = self.context(
            config={"cookie": "hc_session=x"},
            routes={
                f"GET {CLOUD}/usage/credits": {"enabled": False},
                f"GET {CLOUD}/usage/quota": fixture("helmcode/quota.json"),
                f"GET {CLOUD}/billing": (500, ""),
                f"GET {CLOUD}/billing/credits": (500, ""),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["helm-monthly", "helm-monthly-b"])

    def test_nan_credit_plan_replaces_token_quotas(self):
        ctx = self.context(
            config={"cookie": "nb_session=x", "region": "nanBuilders"},
            routes={f"GET {NAN}/usage/credits": fixture("helmcode/credits-usage.json")},
        )
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (1750.5, 7000))
        self.assertTrue(credits["resetAt"].startswith("2026-12-06T16:01:55"))
        self.assertEqual(record["balances"][0]["amount"], 25)
        self.assertEqual(record["detail"], "NaN Builders")
        self.assertEqual(len(self.transport.requests), 1)

    def test_browser_falls_back_to_nan_after_cloud_rejects(self):
        ctx = self.context(
            settings={"browserCookies": {"enabled": True}}, browser_cookie="s=b",
            routes={
                f"GET {CLOUD}/usage/credits": (401, {}),
                f"GET {NAN}/usage/credits": fixture("helmcode/credits-usage.json"),
            },
        )
        self.assertEqual(self.normalized(ctx)["detail"], "NaN Builders")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "hc_session=old"}, routes={f"GET {CLOUD}/usage/credits": (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_credit_plan(self):
        ctx = self.context(config={"cookie": "hc_session=x"}, routes={f"GET {CLOUD}/usage/credits": {"tier": "x"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
