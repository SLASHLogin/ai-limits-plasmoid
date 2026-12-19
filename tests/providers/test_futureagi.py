#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

OVERVIEW = "GET https://api.futureagi.com/usage/v2/usage-overview/"
CONFIG = {"apiKey": "fi-key", "secretKey": "fi-secret"}


class FutureAGITest(ProviderTestCase):
    provider = "futureagi"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_secret_key_is_required(self):
        record = self.fetch(self.context(config={"apiKey": "fi-key"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_credits_and_requests_against_free_allowances(self):
        ctx = self.context(config=CONFIG, routes={OVERVIEW: fixture("futureagi/overview.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Credits", "Requests"])
        credits, requests = self.window(record, "Credits"), self.window(record, "Requests")
        self.assertEqual((credits["used"], credits["limit"]), (500, 2000))
        self.assertEqual((requests["used"], requests["remaining"]), (150000, 0))
        self.assertTrue(credits["resetAt"].startswith("2026-12-15T00:00:00"))
        self.assertEqual(record["detail"], "Free · $1.25 estimated")
        self.assertEqual(self.transport.header(0, "X-Api-Key"), "fi-key")
        self.assertEqual(self.transport.header(0, "X-Secret-Key"), "fi-secret")
        self.assertNoSecrets(record, "fi-key", "fi-secret")

    def test_zero_allowance_has_no_meter(self):
        body = fixture("futureagi/overview.json")
        body["result"]["dimensions"][0]["free_allowance"] = 0
        ctx = self.context(env={"FI_API_KEY": "a", "FI_SECRET_KEY": "b"}, routes={OVERVIEW: body})
        self.assertEqual([w["label"] for w in self.fetch(ctx)["windows"]], ["Requests"])

    def test_unrecognized_overview(self):
        ctx = self.context(config=CONFIG, routes={OVERVIEW: {"status": False, "result": "nope"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_keys(self):
        self.assertEqual(self.fetch(self.context(config=CONFIG, routes={OVERVIEW: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
