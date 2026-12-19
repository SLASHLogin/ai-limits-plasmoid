#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USER = "GET https://longcat.chat/api/v1/user-current"
SUMMARY = "POST https://longcat.chat/api/pay/quota/metering/token-packs/summary"
USAGE = "GET https://longcat.chat/api/lc-platform/v1/tokenUsage"
FUEL = "GET https://longcat.chat/api/lc-platform/v1/pending-fuel-packages"


class LongCatTest(ProviderTestCase):
    provider = "longcat"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_active_token_pack_and_fuel_packs(self):
        ctx = self.context(
            config={"cookie": "Cookie: session=lc-secret"},
            routes={USER: fixture("longcat/user.json"), SUMMARY: fixture("longcat/summary.json"),
                    FUEL: fixture("longcat/fuel.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        tokens = self.window(record, "Tokens")
        self.assertEqual((tokens["used"], tokens["limit"]), (1250000, 5000000))
        fuel = self.window(record, "Fuel pack")
        self.assertEqual((fuel["remaining"], fuel["limit"]), (150000, 300000))
        self.assertEqual(fuel["resetAt"], "2026-12-06T12:00:00+00:00")
        self.assertEqual(self.transport.header(0, "Cookie"), "session=lc-secret")
        self.assertNoSecrets(record, "lc-secret", "Example User")

    def test_legacy_token_usage_when_no_active_lot(self):
        ctx = self.context(
            env={"LONGCAT_MANUAL_COOKIE": "session=x"},
            routes={USER: fixture("longcat/user.json"), SUMMARY: (500, ""),
                    USAGE: fixture("longcat/token_usage.json"), FUEL: {"code": 0, "data": {}}},
        )
        record = self.normalized(ctx)
        tokens = self.window(record, "Tokens")
        self.assertEqual((tokens["used"], tokens["limit"]), (600000, 1000000))
        self.assertEqual(len(record["windows"]), 1)

    def test_expired_session_code(self):
        ctx = self.context(config={"cookie": "session=x"}, routes={USER: {"code": 401, "message": "login"}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": "session=x"}, routes={USER: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_usage_fields_do_not_invent_zero(self):
        ctx = self.context(
            config={"cookie": "session=x"},
            routes={
                USER: fixture("longcat/user.json"),
                SUMMARY: {"code": 0, "data": {"currentLot": {"status": "ACTIVE", "totalToken": 1000}}},
                FUEL: {"code": 0, "data": {"totalQuota": 500, "list": []}},
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
