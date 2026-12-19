#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BALANCE = "GET https://ollama.com/api/balance"
SETTINGS = "GET https://ollama.com/settings"
COOKIE = "__Secure-session=sess-secret; theme=dark"


class OllamaTest(ProviderTestCase):
    provider = "ollama"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_monthly_allowance_and_purchased_credits(self):
        ctx = self.context(config={"apiKey": "ollama-secret"}, routes={BALANCE: fixture("ollama/balance-monthly.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (7.5, 60, "USD"))
        self.assertTrue(month["resetAt"].startswith("2026-12-15T00:00:00"))
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 12.25, "currency": "USD"}])
        self.assertEqual(record["detail"], "$7.50 used this month")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ollama-secret")
        self.assertNoSecrets(record, "ollama-secret")

    def test_api_key_legacy_session_and_weekly(self):
        ctx = self.context(env={"OLLAMA_API_KEY": "k"}, routes={BALANCE: fixture("ollama/balance-legacy.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 28.0)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 59.5)

    def test_rejected_api_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={BALANCE: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_cookie_reads_settings_page(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={SETTINGS: fixture("ollama/settings.html")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual(month["usedPercentage"], 12.5)
        self.assertTrue(month["resetAt"].startswith("2026-12-30T15:14:29"))
        self.assertEqual(record["balances"][0]["amount"], 18.25)
        self.assertEqual(record["detail"], "pro · $4.50 used this month")
        self.assertEqual(self.transport.header(0, "Cookie"), COOKIE)
        self.assertNoSecrets(record, "sess-secret")

    def test_cookie_legacy_meters(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={SETTINGS: fixture("ollama/settings-legacy.html")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 12.5)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 33.0)
        self.assertEqual(record["detail"], "Free")

    def test_browser_cookie_only_when_opted_in(self):
        routes = {SETTINGS: fixture("ollama/settings.html")}
        self.assertIsNone(self.fetch(self.context(browser_cookie=COOKIE, routes=routes)))
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie=COOKIE, routes=routes)
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_signed_out_page_is_unauthenticated(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={SETTINGS: fixture("ollama/signin.html")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_expired_cookie_falls_back_to_api_key(self):
        ctx = self.context(
            config={"cookie": COOKIE, "apiKey": "k"},
            routes={SETTINGS: fixture("ollama/signin.html"), BALANCE: fixture("ollama/balance-monthly.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([r["url"] for r in self.transport.requests],
                         ["https://ollama.com/settings", "https://ollama.com/api/balance"])


if __name__ == "__main__":
    unittest.main()
