#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

SUMMARY = "GET https://api.sailresearch.com/v2/usage/summary"


class SailResearchTest(ProviderTestCase):
    provider = "sailresearch"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_cents_become_dollars(self):
        ctx = self.context(config={"apiKey": "sail-secret"}, routes={SUMMARY: fixture("sailresearch/summary.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 123.4567, "currency": "USD"}])
        self.assertEqual(record["detail"], "$12.34 last 30d")
        self.assertEqual(self.transport.requests[0]["url"], SUMMARY.split(" ")[1] + "?range=30d")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sail-secret")
        self.assertNoSecrets(record, "sail-secret")

    def test_free_range_negative_balance_from_env(self):
        body = fixture("sailresearch/summary.json") | {"effective_range": "7d", "balance": -250}
        record = self.fetch(self.context(env={"SAIL_API_KEY": "env"}, routes={SUMMARY: body}))
        self.assertEqual(record["balances"][0]["amount"], -2.5)
        self.assertEqual(record["detail"], "$12.34 last 7d")

    def test_balance_unavailable_keeps_spend(self):
        body = fixture("sailresearch/summary.json") | {"balance_unavailable": True, "balance": None}
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={SUMMARY: body}))
        self.assertEqual(record["state"], "unknown")
        self.assertEqual(record["detail"], "Balance unavailable · $12.34 last 30d")

    def test_no_billing_account(self):
        body = fixture("sailresearch/summary.json") | {"has_metronome_customer": False}
        record = self.fetch(self.context(config={"apiKey": "k"}, routes={SUMMARY: body}))
        self.assertEqual(record["state"], "error")

    def test_exhausted_and_rejected_keys(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={SUMMARY: (402, {})}))["state"], "error")
        self.assertEqual(self.fetch(self.context(config={"apiKey": "k"}, routes={SUMMARY: (401, {})}))["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
