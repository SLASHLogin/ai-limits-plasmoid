#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://t3.chat/api/trpc/getCustomerData"
CURL = (
    "curl 'https://t3.chat/api/trpc/getCustomerData?batch=1' "
    "-H 'accept: */*' -H 'x-deployment-id: dpl_fixture' -H 'authorization: Bearer nope' "
    "-H 'cookie: session=curl-secret; other=1' --compressed"
)


class T3ChatTest(ProviderTestCase):
    provider = "t3chat"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_base_and_overage_windows(self):
        ctx = self.context(config={"cookie": "Cookie: session=cookie-secret"},
                           routes={USAGE: fixture("t3chat/customer-data.jsonl")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        base = self.window(record, "4h")
        self.assertEqual(base["usedPercentage"], 12.5)
        self.assertTrue(base["resetAt"].startswith("2026-12-01T16:00"))
        overage = self.window(record, "Overage")
        self.assertEqual(overage["usedPercentage"], 34.25)
        self.assertTrue(overage["resetAt"].startswith("2027-01-01T00:00"))
        self.assertEqual(record["detail"], "Pro Plus")
        self.assertEqual(self.transport.header(0, "Cookie"), "session=cookie-secret")
        self.assertEqual(self.transport.header(0, "Origin"), "https://t3.chat")
        self.assertNoSecrets(record, "cookie-secret")

    def test_curl_capture_forwards_allowlisted_headers(self):
        ctx = self.context(config={"cookie": CURL}, routes={USAGE: fixture("t3chat/customer-data.jsonl")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Cookie"), "session=curl-secret; other=1")
        self.assertEqual(self.transport.header(0, "X-Deployment-Id"), "dpl_fixture")
        self.assertIsNone(self.transport.header(0, "Authorization"))

    def test_period_percentage_fallback(self):
        body = fixture("t3chat/customer-data.jsonl").replace('"usageMonthPercentage":34.25,', "")
        ctx = self.context(config={"cookie": "session=x"}, routes={USAGE: body})
        self.assertEqual(self.window(self.normalized(ctx), "Overage")["usedPercentage"], 44)

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "session=x"}, routes={USAGE: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_vercel_challenge(self):
        ctx = self.context(config={"cookie": "session=x"},
                           routes={USAGE: (429, "", {"x-vercel-mitigated": "challenge"})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("cURL", record["detail"])


if __name__ == "__main__":
    unittest.main()
