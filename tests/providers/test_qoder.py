#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

MEMBER = "GET https://qoder.com/api/v2/me/usages/big_model_credits"
MEMBER_CN = "GET https://qoder.com.cn/api/v2/me/usages/big_model_credits"
PRESENTATION = "GET https://qoder.com/sash/api/v2/me/usage"
SHARED = "GET https://qoder.com/api/v1/me/organization-shared-usages/big_model_credits"
USERPLAN = "GET https://qoder.com/api/v1/me/userplan"
BROWSER = {"browserCookies": {"enabled": True}}


class QoderTest(ProviderTestCase):
    provider = "qoder"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_member_quota_merged_with_shared(self):
        ctx = self.context(config={"cookie": "qsess=cookie-secret"}, routes={MEMBER: fixture("qoder/member.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"]), (300, 1200, 900))
        self.assertTrue(credits["resetAt"].startswith("2027-01-01T00:00"))
        self.assertEqual(self.transport.header(0, "Origin"), "https://qoder.com")
        self.assertNoSecrets(record, "cookie-secret")

    def test_china_capture_goes_to_china_site(self):
        curl = "curl 'https://qoder.com.cn/api/v2/me/usages/big_model_credits' -H 'cookie: qsess=cn'"
        ctx = self.context(config={"cookie": curl}, routes={MEMBER_CN: fixture("qoder/member.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "China")
        self.assertEqual(self.transport.header(0, "Cookie"), "qsess=cn")

    def test_teams_member_reads_organization_package(self):
        ctx = self.context(
            settings=BROWSER, browser_cookie="qsess=browser",
            routes={MEMBER: fixture("qoder/member-empty.json"), PRESENTATION: fixture("qoder/organization.json")},
        )
        record = self.normalized(ctx)
        org = self.window(record, "Org")
        self.assertEqual((org["used"], org["limit"]), (1200, 5000))
        self.assertTrue(org["resetAt"].startswith("2026-12-23"))
        self.assertEqual(record["detail"], "Teams")

    def test_enterprise_shared_quota_and_plan_date(self):
        ctx = self.context(
            config={"cookie": "qsess=x"},
            routes={
                MEMBER: fixture("qoder/member-empty.json"),
                PRESENTATION: {"displayMode": "enterprise"},
                SHARED: {"shared_quota": {"quota_summary": {"used_value": 40, "limit_value": 100, "remaining_value": 60}},
                         "organization_pool": {"quota_summary": {"used_value": 9999, "limit_value": 99999}}},
                USERPLAN: {"next_refresh_date": "2026-12-31T00:00:00Z"},
            },
        )
        org = self.window(self.normalized(ctx), "Org")
        self.assertEqual((org["used"], org["limit"]), (40, 100))
        self.assertTrue(org["resetAt"].startswith("2026-12-31"))

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "qsess=old"}, routes={MEMBER: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_browser_tries_china_after_rejected_global(self):
        ctx = self.context(
            settings=BROWSER, browser_cookie="qsess=b",
            routes={MEMBER: (401, {}), MEMBER_CN: fixture("qoder/member.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")


if __name__ == "__main__":
    unittest.main()
