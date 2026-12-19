#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from testkit import ProviderTestCase, fixture, sdk

BATCH = ("GET https://app.kilo.ai/api/trpc/"
         "user.getCreditBlocks,kiloPass.getState,user.getAutoTopUpPaymentMethod")
AUTH_FILE = ".local/share/kilo/auth.json"


class KiloTest(ProviderTestCase):
    provider = "kilo"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(files={AUTH_FILE: {"kilo": {}}})))

    def test_credit_blocks_and_kilo_pass(self):
        ctx = self.context(config={"apiKey": "kilo-secret"}, routes={BATCH: fixture("kilo/batch.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"], credits["remaining"], credits["currency"]),
                         (7.5, 25, 17.5, "USD"))
        kilo_pass = self.window(record, "Pass")
        self.assertEqual((kilo_pass["used"], kilo_pass["limit"]), (7.6, 28.5))
        self.assertTrue(kilo_pass["resetAt"].startswith("2026-12-28"))
        self.assertEqual(record["detail"], "Starter · Auto top-up: $50")
        query = parse_qs(urlsplit(self.transport.requests[0]["url"]).query)
        self.assertEqual(query["batch"], ["1"])
        self.assertEqual(json.loads(query["input"][0]), {"0": {"json": None}, "1": {"json": None}, "2": {"json": None}})
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer kilo-secret")
        self.assertNoSecrets(record, "kilo-secret")

    def test_legacy_credit_shape_and_organization_header(self):
        ctx = self.context(config={"apiKey": "k", "organizationId": "org_42"},
                           routes={BATCH: fixture("kilo/batch-legacy.json")})
        record = self.normalized(ctx)
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (25, 100))
        self.assertNotIn("currency", credits)
        self.assertEqual(record["detail"], "Kilo Pass Pro · Auto top-up: visa")
        self.assertEqual(self.transport.header(0, "X-KILOCODE-ORGANIZATIONID"), "org_42")

    def test_rejected_api_key_falls_back_to_cli_session(self):
        ctx = self.context(env={"KILO_API_KEY": "stale"}, files={AUTH_FILE: {"kilo": {"access": "cli-token"}}},
                           routes={BATCH: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual([self.transport.header(i, "Authorization") for i in range(2)],
                         ["Bearer stale", "Bearer cli-token"])

        ctx = self.context(env={"KILO_API_KEY": "stale"}, files={AUTH_FILE: {"kilo": {"access": "cli-token"}}},
                           routes={BATCH: fixture("kilo/batch.json")})
        inner = ctx._transport

        def reject_stale(method, url, headers, body, timeout):
            if headers.get("Authorization") == "Bearer stale":
                inner.requests.append({"headers": dict(headers)})
                return sdk.Response(401, b"")
            return inner(method, url, headers, body, timeout)

        ctx._transport = reject_stale
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer cli-token")

    def test_cli_session_alone(self):
        ctx = self.context(files={AUTH_FILE: {"kilo": {"access": "cli-token"}}},
                           routes={BATCH: fixture("kilo/batch.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cli-token")

    def test_trpc_unauthorized_error(self):
        body = [{"error": {"json": {"message": "UNAUTHORIZED", "data": {"code": "UNAUTHORIZED"}}}}]
        ctx = self.context(config={"apiKey": "k"}, routes={BATCH: body})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
