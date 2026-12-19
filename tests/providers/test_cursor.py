#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import sqlite3
import unittest

from testkit import FIXED_NOW, ProviderTestCase, fixture, sdk

BASE = "https://cursor.com"
SUMMARY = f"GET {BASE}/api/usage-summary"
ME = f"GET {BASE}/api/auth/me"
SAND = f"POST {BASE}/api/dashboard/get-sand-usage-status"
USAGE = f"GET {BASE}/api/usage"
UNIFIED = f"GET {BASE}/api/dashboard/v2/usage-status"
DB = ".config/Cursor/User/globalStorage/state.vscdb"
AGENT = ".config/cursor/auth.json"


def jwt(subject="auth0|user_01TESTSUBJECT", expires_in=3600):
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    payload = {"sub": subject, "exp": int(FIXED_NOW.timestamp()) + expires_in}
    return f"{part({'alg': 'none'})}.{part(payload)}.c2lnbmF0dXJl"


def routes(**overrides):
    table = {
        SUMMARY: fixture("cursor/usage-summary.json"),
        ME: fixture("cursor/auth-me.json"),
        SAND: fixture("cursor/sand-usage.json"),
        USAGE: fixture("cursor/usage-empty.json"),
    }
    table.update(overrides)
    return table


class CursorTest(ProviderTestCase):
    provider = "cursor"

    def write_db(self, ctx, token):
        path = ctx.home / DB
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
        connection.execute("INSERT INTO ItemTable VALUES ('cursorAuth/accessToken', ?)", (token,))
        connection.commit()
        connection.close()

    def cookie(self, index=0):
        return self.transport.header(index, "Cookie")

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_pasted_cookie_reads_plan_grok_bot_and_on_demand(self):
        ctx = self.context(config={"cookie": "Cookie: WorkosCursorSessionToken=user%3A%3Asecret-cookie"}, routes=routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Total", "Cursor", "Third Party", "Grok Bot 7d", "On-demand"])
        total = self.window(record, "Total")
        self.assertEqual(total["usedPercentage"], 30.0)
        self.assertEqual(total["resetAt"], "2026-12-15T00:00:00+00:00")
        self.assertEqual(self.window(record, "Cursor")["usedPercentage"], 22.5)
        self.assertEqual(self.window(record, "Third Party")["usedPercentage"], 37.5)
        grok_bot = self.window(record, "Grok Bot 7d")
        self.assertEqual((grok_bot["usedPercentage"], grok_bot["resetAt"]), (64.0, "2026-12-04T07:57:50.647000+00:00"))
        spend = self.window(record, "On-demand")
        self.assertEqual((spend["used"], spend["limit"], spend["currency"]), (5.0, 100.0, "USD"))
        self.assertEqual(record["detail"], "Cursor Pro")
        self.assertEqual(self.cookie(), "WorkosCursorSessionToken=user%3A%3Asecret-cookie")
        sand = next(r for r in self.transport.requests if r["method"] == "POST")
        self.assertEqual(sand["headers"]["Origin"], BASE)
        self.assertEqual(sand["body"], b"{}")
        usage = next(r for r in self.transport.requests if "/api/usage?" in r["url"])
        self.assertTrue(usage["url"].endswith("?user=user_01TESTSUBJECT"))
        self.assertNoSecrets(record, "secret-cookie", "user@example.invalid")

    def test_legacy_request_quota_replaces_the_monthly_breakdown(self):
        ctx = self.context(config={"cookie": "WorkosCursorSessionToken=x"},
                           routes=routes(**{USAGE: fixture("cursor/usage-legacy.json")}))
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Requests", "On-demand"])
        requests = self.window(record, "Requests")
        self.assertEqual((requests["used"], requests["limit"], requests["unit"]), (240, 500, "count"))

    def test_unified_weekly_pool_and_monthly_additional_spend(self):
        ctx = self.context(
            config={"cookie": "WorkosCursorSessionToken=x"},
            routes=routes(**{
                SUMMARY: fixture("cursor/usage-summary-unified.json"),
                SAND: fixture("cursor/sand-usage-unified.json"),
                UNIFIED: fixture("cursor/usage-status-unified.json"),
            }),
        )
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["7d", "On-demand"])
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 41.0)
        spend = self.window(record, "On-demand")
        self.assertEqual((spend["used"], spend["limit"], spend["resetAt"]), (7.25, 10.0, "2026-12-25T00:00:00+00:00"))
        self.assertEqual(record["detail"], "Cursor Ultra")
        self.assertFalse(any("/api/usage?" in r["url"] for r in self.transport.requests))

    def test_optional_endpoints_failing_keep_plan_usage(self):
        ctx = self.context(config={"cookie": "WorkosCursorSessionToken=x"},
                           routes=routes(**{SAND: (500, "boom"), ME: (500, "boom")}))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Total", "Cursor", "Third Party", "On-demand"])

    def test_rejected_pasted_cookie_is_final(self):
        token = jwt()
        ctx = self.context(config={"cookie": "WorkosCursorSessionToken=old"},
                           files={AGENT: {"accessToken": token}},
                           routes={SUMMARY: (401, {"error": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 1)

    def test_app_token_is_sent_as_session_cookie(self):
        token = jwt()
        ctx = self.context(routes=routes())
        self.write_db(ctx, token.encode("utf-16-le"))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.cookie(), f"WorkosCursorSessionToken=user_01TESTSUBJECT%3A%3A{token}")
        self.assertNoSecrets(record, token)

    def test_rejected_app_token_falls_back_to_cursor_agent(self):
        app, agent = jwt(subject="auth0|user_app"), jwt(subject="auth0|user_agent")
        ctx = self.context(files={AGENT: {"accessToken": agent}}, routes=routes())
        self.write_db(ctx, app)
        fake = self.transport

        def transport(method, url, headers, body, timeout):
            if "user_app%3A%3A" in headers.get("Cookie", ""):
                fake.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body})
                return sdk.Response(401, b"{}", url=url)
            return fake(method, url, headers, body, timeout)

        ctx._transport = transport
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("user_app%3A%3A", self.cookie(0))
        self.assertIn("user_agent%3A%3A", self.cookie(1))

    def test_expired_local_login_is_not_sent(self):
        ctx = self.context(files={AGENT: {"accessToken": jwt(expires_in=30)}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_stored_session_is_used_before_local_logins(self):
        stored = [
            {"Name": "WorkosCursorSessionToken", "Value": "stored-value", "Domain": "cursor.com",
             "Expires": FIXED_NOW.timestamp() + 86400, "Expires_isDate": True},
            {"Name": "stale", "Value": "gone", "Expires": FIXED_NOW.timestamp() - 1, "Expires_isDate": True},
        ]
        ctx = self.context(files={".local/share/CodexBar/cursor-session.json": stored}, routes=routes())
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.cookie(), "WorkosCursorSessionToken=stored-value")


if __name__ == "__main__":
    unittest.main()
