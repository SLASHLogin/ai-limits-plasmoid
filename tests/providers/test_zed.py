#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

EDITOR = "GET https://cloud.zed.dev/client/users/me"
BILLING = "GET https://cloud.zed.dev/frontend/billing/usage"
SECRET_TOOL = "secret-tool search --all url https://zed.dev"
KEYRING_ITEM = """[/org/freedesktop/secrets/collection/login/7]
label = zed-github-account
secret = keyring-token
created = 2026-11-01 10:00:00
modified = 2026-11-01 10:00:00
schema = org.freedesktop.Secret.Generic
attribute.url = https://zed.dev
attribute.username = 4242
"""
# Zed's data directory: the keyring is only asked when Zed is installed.
INSTALLED = {".local/share/zed/db/0-stable/db.sqlite": ""}


class ZedTest(ProviderTestCase):
    provider = "zed"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(files=INSTALLED, commands={SECRET_TOOL: (1, "")})))

    def test_keyring_is_not_asked_without_zed(self):
        # A locked keyring would prompt on every refresh for a user who
        # never installed Zed.
        ctx = self.context(commands={SECRET_TOOL: KEYRING_ITEM})
        self.assertIsNone(self.fetch(ctx))
        self.assertEqual(self.runner.calls, [])

    def test_the_zed_item_is_picked_from_several(self):
        browser = """[/org/freedesktop/secrets/collection/login/3]
label = zed.dev (Firefox)
secret = browser-password
attribute.url = https://zed.dev
attribute.username = someone@example.com
"""
        ctx = self.context(files=INSTALLED, commands={SECRET_TOOL: KEYRING_ITEM + browser},
                           routes={EDITOR: fixture("zed/users-me.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "4242 keyring-token")
        ctx = self.context(files=INSTALLED, commands={SECRET_TOOL: browser + KEYRING_ITEM},
                           routes={EDITOR: fixture("zed/users-me.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "4242 keyring-token")

    def test_attributes_on_stderr_join_their_own_item(self):
        out = "[/org/freedesktop/secrets/collection/login/7]\nlabel = zed-github-account\nsecret = keyring-token\n"
        err = "[/org/freedesktop/secrets/collection/login/7]\nattribute.username = 4242\n"
        ctx = self.context(files=INSTALLED, commands={SECRET_TOOL: (0, out, err)},
                           routes={EDITOR: fixture("zed/users-me.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_editor_sign_in_from_the_secret_service(self):
        ctx = self.context(files=INSTALLED, commands={SECRET_TOOL: KEYRING_ITEM},
                           routes={EDITOR: fixture("zed/users-me.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        predictions = self.window(record, "Predictions")
        self.assertEqual((predictions["used"], predictions["limit"]), (10, 20))
        self.assertTrue(predictions["resetAt"].startswith("2026-12-13"))
        self.assertEqual(record["detail"], "Zed Pro Trial · overdue invoices")
        self.assertEqual(self.transport.header(0, "Authorization"), "4242 keyring-token")
        self.assertNoSecrets(record, "keyring-token", "example-login", "Example User")

    def test_manual_editor_credentials_and_unlimited_plan(self):
        body = fixture("zed/users-me.json")
        body["plan"]["usage"]["edit_predictions"]["limit"] = "unlimited"
        body["plan"]["has_overdue_invoices"] = False
        body["plan"]["plan_v3"] = "zed_pro"
        ctx = self.context(config={"userId": "77", "accessToken": "manual-token"}, routes={EDITOR: body})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Zed Pro · unlimited predictions")
        self.assertEqual(self.transport.header(0, "Authorization"), "77 manual-token")
        self.assertEqual(self.runner.calls, [])

    def test_custom_server_must_store_credentials_under_itself(self):
        files = {".config/zed/settings.json": {"server_url": "https://zed.example.com"}}
        ctx = self.context(config={"userId": "1", "accessToken": "t"}, files=files,
                           routes={"GET https://zed.example.com/client/users/me": fixture("zed/users-me.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        files = {".config/zed/settings.json": {"server_url": "https://zed.example.com",
                                                "credentials_url": "https://zed.dev"}}
        ctx = self.context(config={"userId": "1", "accessToken": "t"}, files=files)
        self.assertEqual(self.fetch(ctx)["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_browser_session_reads_token_spend(self):
        ctx = self.context(config={"cookie": "zed.session=sess-abc"}, routes={BILLING: fixture("zed/billing-usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "Predictions")["used"], 12)
        spend = self.window(record, "Spend")
        self.assertEqual((spend["used"], spend["limit"], spend["currency"]), (2.5, 10, "USD"))
        self.assertEqual(record["detail"], "Zed Pro")
        self.assertEqual(self.transport.header(0, "Cookie"), "zed.session=sess-abc")
        self.assertNoSecrets(record, "sess-abc")

    def test_browser_session_without_spend_cap(self):
        body = fixture("zed/billing-usage.json")
        body["current_usage"]["token_spend"]["limit_in_cents"] = None
        body["current_usage"]["edit_predictions"]["limit"] = None
        ctx = self.context(config={"cookie": "zed.session=s"}, routes={BILLING: body})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Zed Pro · $2.50 spent · unlimited predictions")

    def test_rejected_credentials(self):
        ctx = self.context(config={"userId": "1", "accessToken": "bad"}, routes={EDITOR: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(config={"cookie": "zed.session=old"}, routes={BILLING: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
