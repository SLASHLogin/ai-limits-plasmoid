#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from testkit import ProviderTestCase, fixture

AUTH_API = "GET https://api.factory.ai/api/app/auth/me"
AUTH_APP = "GET https://app.factory.ai/api/app/auth/me"
LIMITS = "GET https://api.factory.ai/api/billing/limits"
USAGE_API = "GET https://api.factory.ai/api/organization/subscription/usage"


def jwt(subject):
    claims = base64.urlsafe_b64encode(json.dumps({"sub": subject}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{claims}.sig"


class FactoryTest(ProviderTestCase):
    provider = "factory"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(config={"cookie": "unrelated=1"})))

    def test_token_rate_limits(self):
        ctx = self.context(config={"apiKey": "fk-secret"},
                           routes={AUTH_API: fixture("factory/auth-me.json"),
                                   LIMITS: fixture("factory/billing-limits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]],
                         ["5h", "7d", "Month", "Core 5h", "Core 7d", "Core Month"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 12)
        self.assertTrue(self.window(record, "5h")["resetAt"].startswith("2026-12-01T13:00"))
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 34)
        # An expired monthly window reads as reset, as on Factory's web app.
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 0)
        self.assertEqual(self.window(record, "Core 7d")["usedPercentage"], 8)
        self.assertEqual(record["balances"], [{"id": "extra", "label": "Extra", "amount": 25, "currency": "USD"}])
        self.assertEqual(record["detail"], "Factory Team · Fallback: core")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer fk-secret")
        self.assertEqual(self.transport.header(0, "x-factory-client"), "web-app")
        self.assertNoSecrets(record, "fk-secret", "someone@example.invalid", "Example Org")

    def test_legacy_standard_and_premium_from_dotenv_key(self):
        auth = fixture("factory/auth-me.json")
        auth["organization"]["subscription"]["orbSubscription"]["plan"]["name"] = "Pro Seats"
        ctx = self.context(files={".factory/.env": "# keys\nexport FACTORY_API_KEY=fk-dotenv\n"},
                           routes={AUTH_API: auth, LIMITS: (404, {}),
                                   USAGE_API: fixture("factory/subscription-usage.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Standard", "Premium"])
        self.assertEqual(self.window(record, "Standard")["usedPercentage"], 10)
        # A zero ratio that contradicts real usage is recomputed from the allowance.
        self.assertEqual(self.window(record, "Premium")["usedPercentage"], 30)
        self.assertTrue(self.window(record, "Premium")["resetAt"].startswith("2026-12-01"))
        self.assertEqual(record["detail"], "Factory Team · Pro Seats")
        query = parse_qs(urlsplit(self.transport.requests[2]["url"]).query)
        self.assertEqual(query, {"useCache": ["true"], "userId": ["user-1"]})
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer fk-dotenv")

    def test_cookie_session_uses_access_token_bearer(self):
        token = jwt("user_jwt")
        auth = fixture("factory/auth-me.json")
        del auth["userProfile"]["id"]
        ctx = self.context(config={"cookie": f"access-token={token}; wos-session=abc"},
                           routes={AUTH_API: auth, LIMITS: (404, {}),
                                   USAGE_API: fixture("factory/subscription-usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), f"Bearer {token}")
        self.assertEqual(self.transport.header(0, "Cookie"), f"access-token={token}; wos-session=abc")
        self.assertIn("userId=user_jwt", self.transport.requests[2]["url"])
        self.assertNoSecrets(record, token, "abc")

    def test_rejected_key_tries_app_host_then_reports(self):
        ctx = self.context(env={"FACTORY_API_KEY": "bad"}, routes={AUTH_API: (401, {}), AUTH_APP: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 2)

    def test_rejected_key_falls_back_to_cookie(self):
        routes = {AUTH_API: (401, {}), AUTH_APP: (401, {})}
        ctx = self.context(config={"apiKey": "bad", "cookie": "wos-session=abc"}, routes=routes)
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.transport.header(2, "Cookie"), "wos-session=abc")


if __name__ == "__main__":
    unittest.main()
