#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CREDITS = "GET https://tinyapi.rest/api/user/credits"
COOKIE = "__Secure-authjs.session-token=session-secret"


class TinyApiTest(ProviderTestCase):
    provider = "tinyapi"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_session(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "theme=dark"})))

    def test_available_credits(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: fixture("tinyapi/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 1520.5, "unit": "credits"}])
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "session-secret")

    def test_chunked_session_cookie_and_zero_balance(self):
        cookie = "__Secure-authjs.session-token.0=part-a; __Secure-authjs.session-token.1=part-b"
        ctx = self.context(config={"cookie": cookie}, routes={CREDITS: {"success": True, "data": {"totalAvailable": 0}}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"][0]["amount"], 0)
        self.assertEqual(self.transport.header(0, "Cookie"), cookie)

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (401, {"error": "UNAUTHORIZED"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_response_is_an_error_not_zero(self):
        for body in ({"success": False}, {"success": True, "data": {"totalAvailable": -1}}, "oops"):
            ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: body})
            self.assertEqual(self.fetch(ctx)["state"], "error", body)


if __name__ == "__main__":
    unittest.main()
