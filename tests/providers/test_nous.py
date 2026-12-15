#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest

from testkit import ProviderTestCase, fixture

ACCOUNT = "GET https://portal.nousresearch.com/api/oauth/account"


def jwt(exp):
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{payload}.sig"


class NousTest(ProviderTestCase):
    provider = "nous"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_hermes_login(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_hermes_auth_file_without_a_nous_login_is_not_configured(self):
        ctx = self.context(files={".hermes/auth.json": {"providers": {"openrouter": {"api_key": "x"}}}})
        self.assertIsNone(self.fetch(ctx))

    def test_usage_windows_from_the_hermes_login(self):
        ctx = self.context(
            files={".hermes/auth.json": fixture("nous/auth.json")},
            routes={ACCOUNT: fixture("nous/account-windows.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["1d", "7d", "30d", "Large models"])
        self.assertAlmostEqual(self.window(record, "1d")["usedPercentage"], 0.08)
        self.assertAlmostEqual(self.window(record, "7d")["usedPercentage"], 39.15)
        self.assertAlmostEqual(self.window(record, "30d")["usedPercentage"], 40.41)
        self.assertAlmostEqual(self.window(record, "Large models")["usedPercentage"], 25.0)
        self.assertTrue(self.window(record, "1d")["resetAt"].startswith("2026-12-03"))
        # The zero legacy grant is not shown as an exhausted Month window.
        self.assertEqual(
            [(b["label"], b["amount"]) for b in record["balances"]],
            [("Top-up", 2.5), ("Total usable", 2.5)])
        self.assertEqual(record["detail"], "Ultra")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer hermes-fixture-token")
        self.assertNoSecrets(record, "hermes-fixture-token", "hermes-fixture-refresh", "dev@example.com")

    def test_legacy_monthly_credits(self):
        ctx = self.context(
            env={"NOUS_PORTAL_ACCESS_TOKEN": jwt(1893456000)},
            routes={ACCOUNT: fixture("nous/account-credits.json")},
        )
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["remaining"], month["limit"], month["currency"]), (165, 55, 220, "USD"))
        self.assertTrue(month["resetAt"].startswith("2026-12-12T04:29"))
        self.assertEqual(record["balances"][0]["amount"], 19.25)
        self.assertEqual(record["balances"][1]["amount"], 74.25)

    def test_shared_copy_and_credential_pool(self):
        pool = {"credential_pool": {"nous": [
            {"access_token": "expired-token", "expires_at": "2000-01-01T00:00:00Z"},
            {"access_token": "current-token", "expires_at": "2999-01-01T00:00:00Z"},
        ]}}
        ctx = self.context(
            files={".hermes/shared/nous_auth.json": pool},
            routes={ACCOUNT: fixture("nous/account-credits.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer current-token")

    def test_untrusted_stored_portal_falls_back_to_the_default(self):
        auth = fixture("nous/auth.json")
        auth["providers"]["nous"]["portal_base_url"] = "https://portal.example.net"
        ctx = self.context(
            files={".hermes/auth.json": auth},
            routes={ACCOUNT: fixture("nous/account-credits.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_https_portal_override(self):
        ctx = self.context(
            env={"NOUS_PORTAL_ACCESS_TOKEN": "opaque", "NOUS_PORTAL_BASE_URL": "https://preview.nousresearch.com/"},
            routes={"GET https://preview.nousresearch.com/api/oauth/account": fixture("nous/account-credits.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_refused_portal_override_fails_instead_of_using_the_default(self):
        for override in ("http://portal.nousresearch.com", "https://portal.nousresearch.com/api", "https://u:p@x.com"):
            ctx = self.context(env={"NOUS_PORTAL_ACCESS_TOKEN": "opaque", "NOUS_PORTAL_BASE_URL": override})
            record = self.fetch(ctx)
            self.assertEqual(record["state"], "error", override)
            self.assertEqual(self.transport.requests, [], override)

    def test_custom_hermes_home_is_exclusive(self):
        ctx = self.context(
            env={"HERMES_HOME": "/nonexistent/hermes-profile"},
            files={".hermes/auth.json": fixture("nous/auth.json")},
        )
        self.assertIsNone(self.fetch(ctx))

    def test_expired_login_asks_for_hermes_without_a_request(self):
        auth = fixture("nous/auth.json")
        auth["providers"]["nous"]["expires_at"] = "2026-12-01T12:00:30+00:00"
        record = self.fetch(self.context(files={".hermes/auth.json": auth}))
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("hermes", record["detail"])
        self.assertEqual(self.transport.requests, [])

    def test_expired_environment_token(self):
        record = self.fetch(self.context(env={"NOUS_PORTAL_ACCESS_TOKEN": jwt(1000)}))
        self.assertEqual(record["state"], "unauthenticated")

    def test_rejected_token(self):
        ctx = self.context(config={"accessToken": "bad"}, routes={ACCOUNT: (401, {})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("hermes", record["detail"])

    def test_malformed_amounts_and_empty_accounts_fail(self):
        for body in ({"purchased_credits_remaining": True}, {"purchased_credits_remaining": "NaN"},
                     {"subscription": {}}, {}, [], None):
            ctx = self.context(config={"accessToken": "t"}, routes={ACCOUNT: (200, body)})
            self.assertEqual(self.fetch(ctx)["state"], "error", body)

    def test_decimal_strings_and_exhausted_grant(self):
        body = {"subscription": {"monthly_credits": "22", "credits_remaining": "0", "rollover_credits": "1.5"},
                "purchased_credits_remaining": "3.25"}
        ctx = self.context(config={"accessToken": "t"}, routes={ACCOUNT: body})
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["remaining"]), (22, 0))
        self.assertEqual(record["balances"], [{"id": "topup", "label": "Top-up", "amount": 3.25, "currency": "USD"}])


if __name__ == "__main__":
    unittest.main()
