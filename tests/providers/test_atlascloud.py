#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://api.atlascloud.ai/public/v1/balance"


class AtlasCloudTest(ProviderTestCase):
    provider = "atlascloud"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_account_balance(self):
        ctx = self.context(config={"apiKey": "atlas-secret"}, routes={BALANCE: fixture("atlascloud/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "balance", "label": "Balance", "amount": 18.4, "currency": "USD"}])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer atlas-secret")
        self.assertNoSecrets(record, "atlas-secret")

    def test_negative_balance_is_kept(self):
        payload = fixture("atlascloud/balance.json")
        payload["available"]["value"] = "-2.5"
        ctx = self.context(env={"ATLASCLOUD_API_KEY": "env"}, routes={BALANCE: payload})
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], -2.5)

    def test_non_usd_or_malformed_balance_is_an_error(self):
        for change in ({"currency": "eur"}, {"value": 18.4}, {"value": "lots"}):
            payload = fixture("atlascloud/balance.json")
            payload["available"].update(change)
            ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: payload})
            self.assertEqual(self.fetch(ctx)["state"], "error", change)

    def test_rejected_key_and_rate_limit(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"apiKey": "k"}, routes={BALANCE: (429, {}, {"Retry-After": "3"})})
        self.assertEqual(self.fetch(ctx)["state"], "rateLimited")


if __name__ == "__main__":
    unittest.main()
