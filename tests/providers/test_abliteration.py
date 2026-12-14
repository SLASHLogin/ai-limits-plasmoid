#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CREDITS = "GET https://api.abliteration.ai/v1/credits"


class AbliterationTest(ProviderTestCase):
    provider = "abliteration"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credits_left(self):
        ctx = self.context(config={"apiKey": "ab-secret"}, routes={CREDITS: fixture("abliteration/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 37.75, "currency": "USD"}])
        self.assertEqual(record["detail"], "$12.25 of $50.00 used")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ab-secret")
        self.assertNoSecrets(record, "ab-secret")

    def test_overspent_floors_at_zero(self):
        payload = {"data": {"total_credits": 5, "total_usage": 6.5}}
        ctx = self.context(env={"ABLITERATION_API_KEY": "env"}, routes={CREDITS: payload})
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], 0.0)

    def test_malformed_credits_is_an_error(self):
        ctx = self.context(config={"apiKey": "k"}, routes={CREDITS: {"data": {"total_credits": "50", "total_usage": 1}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={CREDITS: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
