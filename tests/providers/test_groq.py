#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest
from urllib.parse import urlencode

from testkit import ProviderTestCase, fixture

STYTCH = "POST https://api.stytchb2b.groq.com/sdk/v1/b2b/sessions/authenticate"
ACTIVITY = "GET https://api.groq.com/platform/v1/organizations/org_fixture/activity"
PROMETHEUS = "GET https://api.groq.com/v1/metrics/prometheus/api/v1/query"


def jwt(claims):
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return f"{part({'alg': 'RS256'})}.{part(claims)}.signature"


JWT = jwt({"https://groq.com/organization": {"id": "org_fixture"}, "exp": 1796130000})


class GroqTest(ProviderTestCase):
    provider = "groq"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_session_cookie_refreshed_then_spend_summed(self):
        ctx = self.context(
            config={"cookie": "stytch_session=opaque-secret; other=1"},
            routes={STYTCH: {"data": {"session_jwt": JWT}}, ACTIVITY: fixture("groq/activity.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["detail"], "$5.80 in 30 days")
        expected = base64.b64encode(
            b"public-token-live-58df57a9-a1f5-4066-bc0c-2ff942db684f:opaque-secret").decode()
        self.assertEqual(self.transport.header(0, "Authorization"), f"Basic {expected}")
        self.assertEqual(self.transport.header(1, "Authorization"), f"Bearer {JWT}")
        self.assertIn("start_date=1793577600", self.transport.requests[1]["url"])
        self.assertIn("end_date=1796169600", self.transport.requests[1]["url"])
        self.assertNoSecrets(record, "opaque-secret", JWT)

    def test_jwt_from_set_cookie_when_body_is_empty(self):
        ctx = self.context(
            env={"GROQ_SESSION_TOKEN": "opaque"},
            routes={
                STYTCH: (200, {"data": {"session_jwt": ""}}, {"Set-Cookie": f"stytch_session_jwt={JWT}; Path=/; Secure"}),
                ACTIVITY: fixture("groq/activity.json"),
            },
        )
        self.assertEqual(self.fetch(ctx)["detail"], "$5.80 in 30 days")

    def test_direct_jwt_used_when_refresh_fails(self):
        ctx = self.context(
            config={"cookie": f"stytch_session=old; stytch_session_jwt={JWT}"},
            routes={STYTCH: (401, {}), ACTIVITY: fixture("groq/activity.json")},
        )
        self.assertEqual(self.fetch(ctx)["detail"], "$5.80 in 30 days")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": "stytch_session=old"}, routes={STYTCH: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_enterprise_prometheus_rates(self):
        def query(expression):
            return f"{PROMETHEUS}?{urlencode({'query': expression})}"

        ctx = self.context(env={"GROQ_API_KEY": "gsk_secret"}, routes={
            query("sum(model_project_id_status_code:requests:rate5m)"): fixture("groq/prometheus-requests.json"),
            query("sum(model_project_id:tokens_in:rate5m)"): fixture("groq/prometheus-tokens.json"),
            query("sum(model_project_id:tokens_out:rate5m)"): fixture("groq/prometheus-tokens.json"),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["detail"], "45.0 req/min · 12000 tok/min")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer gsk_secret")
        self.assertNoSecrets(record, "gsk_secret")

    def test_a_plain_http_override_fails_closed(self):
        for bad in ("http://gw.local", "http:gw.local", "https://[::1", "https://user:pass@gw.local",
                    "https://gw.local/v1 extra"):
            ctx = self.context(config={"apiKey": "gsk_secret", "apiUrl": bad})
            self.assertEqual(self.fetch(ctx)["state"], "error", bad)
            self.assertEqual(self.transport.requests, [], bad)

    def test_an_uppercase_scheme_override_is_used(self):
        ctx = self.context(config={"apiKey": "gsk_std", "apiUrl": "HTTPS://gw.example.com"},
                           routes={"GET https://gw.example.com/metrics/prometheus/api/v1/query": (404, "")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertTrue(self.transport.requests[0]["url"].startswith("https://gw.example.com/"))

    def test_standard_key_has_no_metrics(self):
        ctx = self.context(config={"apiKey": "gsk_std"}, routes={PROMETHEUS: (404, "")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("Enterprise", record["detail"])

    def test_rejects_traversal_org_in_jwt_and_malformed_activity_cost(self):
        bad_jwt = jwt({"https://groq.com/organization": {"id": "org_123/../../other"}})
        ctx = self.context(config={"sessionJwt": bad_jwt})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

        ctx = self.context(config={"sessionJwt": JWT},
                           routes={ACTIVITY: {"data": [{"cost": "not-a-number"}]}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
