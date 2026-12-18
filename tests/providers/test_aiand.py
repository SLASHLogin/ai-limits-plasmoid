#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

FIRST = "GET https://api.aiand.com/logs?range=30days&limit=100"
SECOND = ("GET https://api.aiand.com/logs?range=30days&limit=100"
          "&after=2026-12-01T09%3A30%3A00Z&after_id=log_1b")


class AiAndTest(ProviderTestCase):
    provider = "aiand"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_spend_summed_across_pages(self):
        ctx = self.context(config={"apiKey": "sk-aiand-secret"}, routes={
            FIRST: fixture("aiand/page1.json"), SECOND: fixture("aiand/page2.json")})
        record = self.normalized(ctx)
        # No quota or balance: the spend is the detail line.
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        # 0.1 + 0.2 + 12.0000001 in exact decimals; the JPY row is not mixed in.
        self.assertEqual(record["detail"], "$12.30 last 30 days")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sk-aiand-secret")
        self.assertEqual(len(self.transport.requests), 2)
        self.assertNoSecrets(record, "sk-aiand-secret")

    def test_page_cap_is_labelled_partial(self):
        page = fixture("aiand/page1.json")
        ctx = self.context(env={"AIAND_API_KEY": "k"}, routes={FIRST: page, SECOND: page})
        record = self.fetch(ctx)
        self.assertEqual(len(self.transport.requests), 10)
        self.assertEqual(record["detail"], "$3.00 last 30 days (partial)")

    def test_no_requests(self):
        ctx = self.context(config={"apiKey": "k"}, routes={FIRST: {"data": [], "has_more": False}})
        self.assertEqual(self.fetch(ctx)["detail"], "No requests in the last 30 days")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={FIRST: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_out_of_credits(self):
        ctx = self.context(config={"apiKey": "k"}, routes={FIRST: (402, "")})
        self.assertIn("out of credits", self.fetch(ctx)["detail"])

    def test_invalid_payload(self):
        ctx = self.context(config={"apiKey": "k"}, routes={FIRST: {"data": "nope"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
