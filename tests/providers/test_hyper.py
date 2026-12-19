#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

DASHBOARD = "GET https://hyper.charm.land/"
CREDITS = "GET https://hyper.charm.land/v1/credits"
COOKIE = "session=session-secret"


class HyperTest(ProviderTestCase):
    provider = "hyper"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_key_or_session(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_session_reads_the_dashboard(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={DASHBOARD: fixture("hyper/dashboard.html")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 1250.5, "unit": "HC"}])
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "session-secret")

    def test_api_key_reads_credits_without_cookies(self):
        ctx = self.context(env={"HYPER_API_KEY": "hyper-key"}, routes={CREDITS: fixture("hyper/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["balances"][0]["amount"], 42.5)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer hyper-key")
        self.assertIsNone(self.transport.header(0, "Cookie"))
        self.assertNoSecrets(record, "hyper-key")

    def test_expired_session_falls_back_to_the_key(self):
        ctx = self.context(
            config={"cookie": COOKIE, "apiKey": "hyper-key"},
            routes={DASHBOARD: fixture("hyper/landing.html"), CREDITS: fixture("hyper/credits.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"][0]["amount"], 42.5)
        self.assertIsNone(self.transport.header(1, "Cookie"))

    def test_unreachable_session_falls_back_to_the_key(self):
        ctx = self.context(
            config={"cookie": COOKIE, "apiKey": "hyper-key"},
            routes={DASHBOARD: OSError("down"), CREDITS: fixture("hyper/credits.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_expired_session_without_a_key(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={DASHBOARD: fixture("hyper/landing.html")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_web_source_ignores_the_key(self):
        ctx = self.context(config={"apiKey": "hyper-key", "source": "web"})
        self.assertIsNone(self.fetch(ctx))

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={CREDITS: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_malformed_balances_fail_instead_of_guessing(self):
        for body in ({"balance": -1}, {"balance": "12"}, {}):
            ctx = self.context(config={"apiKey": "k"}, routes={CREDITS: body})
            self.assertEqual(self.fetch(ctx)["state"], "error", body)
        page = '<a href="/teams/11111111-2222-3333-4444-555555555555/dashboard">D</a><p>Hypercredits Available</p>'
        ctx = self.context(config={"cookie": COOKIE}, routes={DASHBOARD: page})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
