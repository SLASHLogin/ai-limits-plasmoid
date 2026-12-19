#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sqlite3
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://opencode.ai/zen/go/v1/usage"
ORGS = "GET https://opencode.ai/console/api/orgs"
STATUS = "GET https://opencode.ai/console/api/go/status"
BILLING = "GET https://opencode.ai/console/api/billing/status"
CONSOLE = "__Host-console_session=console-secret"
DB = ".local/share/opencode/opencode.db"


def credential_db(ctx, rows):
    path = ctx.home / DB
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE credential (id TEXT PRIMARY KEY, integration_id TEXT, label TEXT, value TEXT, "
        "connector_id TEXT, method_id TEXT, active INTEGER, time_created INTEGER, time_updated INTEGER)")
    for index, (integration, active, value) in enumerate(rows):
        connection.execute("INSERT INTO credential (id, integration_id, value, active) VALUES (?, ?, ?, ?)",
                           (f"cred_{index}", integration, json.dumps(value), 1 if active else 0))
    connection.commit()
    connection.close()


class OpenCodeGoTest(ProviderTestCase):
    provider = "opencodego"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_quota(self):
        ctx = self.context(config={"apiKey": "oc-secret"}, routes={USAGE: fixture("opencodego/usage.json")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        self.assertEqual(self.window(record, "5h")["used_percentage"], 42.5)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T13:00:00+00:00")
        # The API reports percentage units: 0.5 is half a percent, not 50%.
        self.assertEqual(self.window(record, "7d")["used_percentage"], 0.5)
        self.assertEqual(self.window(record, "Month")["used_percentage"], 61.0)
        self.assertEqual(self.window(record, "Month")["resetAt"], "2026-12-19T00:00:00+00:00")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer oc-secret")
        self.assertNoSecrets(self.normalized(self.context(
            env={"OPENCODE_API_KEY": "oc-secret"}, routes={USAGE: fixture("opencodego/usage.json")})), "oc-secret")

    def test_api_key_with_session_adds_zen_balance(self):
        ctx = self.context(
            config={"apiKey": "oc-secret", "cookie": CONSOLE},
            routes={USAGE: fixture("opencodego/usage.json"), ORGS: fixture("opencodego/orgs.json"),
                    BILLING: fixture("opencodego/billing-status.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(len(record["windows"]), 3)
        self.assertAlmostEqual(record["balances"][0]["amount"], 27.86781005)

    def test_rejected_api_key_never_borrows_cli_login(self):
        ctx = self.context(
            config={"apiKey": "bad"},
            files={".local/share/opencode/auth.json": fixture("opencodego/auth.json")},
            routes={USAGE: (401, {"error": "invalid key"})},
        )
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 1)

    def test_console_session_quota_and_balance(self):
        ctx = self.context(
            config={"cookie": CONSOLE},
            routes={ORGS: fixture("opencodego/orgs.json"), STATUS: fixture("opencodego/go-status.json"),
                    BILLING: fixture("opencodego/billing-status.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        record = self.fetch(self.context(
            config={"cookie": CONSOLE},
            routes={ORGS: fixture("opencodego/orgs.json"), STATUS: fixture("opencodego/go-status.json"),
                    BILLING: fixture("opencodego/billing-status.json")},
        ))
        self.assertEqual(self.window(record, "5h")["used_percentage"], 25.0)
        self.assertEqual(self.window(record, "7d")["used_percentage"], 40.0)
        month = self.window(record, "Month")
        self.assertEqual(month["used_percentage"], 10.0)
        # The month meter has no reset of its own: the period end stands in.
        self.assertEqual(month["resetAt"], "2026-12-19T00:00:00+00:00")
        self.assertEqual(record["balances"][0]["label"], "Zen balance")

    def test_no_subscription_shows_balance_only(self):
        ctx = self.context(
            config={"cookie": CONSOLE},
            routes={ORGS: fixture("opencodego/orgs.json"), STATUS: (200, "null"),
                    BILLING: fixture("opencodego/billing-status.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertAlmostEqual(record["balances"][0]["amount"], 27.86781005)

    def test_legacy_go_page(self):
        ctx = self.context(
            config={"cookie": "auth=legacy-secret", "workspaceId": "wrk_LEGACY1"},
            routes={
                STATUS: (500, ""),
                "GET https://opencode.ai/workspace/wrk_LEGACY1/go": fixture("opencodego/legacy-go-page.html"),
                BILLING: (500, ""),
                "GET https://opencode.ai/_server": (500, ""),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["used_percentage"] for w in record["windows"]], [17.0, 75.0, 91.0])
        self.assertEqual(record["balances"], [])

    def test_cli_login_from_credential_table(self):
        ctx = self.context(routes={USAGE: fixture("opencodego/usage.json")})
        credential_db(ctx, [
            ("opencode", True, {"type": "oauth", "access": "oc-general", "expires": 1_900_000_000_000}),
            ("opencode-go", True, {"type": "key", "key": "oc-go-db-key"}),
        ])
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer oc-go-db-key")

    def test_expired_cli_oauth_login(self):
        ctx = self.context(routes={})
        credential_db(ctx, [("opencode", True, {"type": "oauth", "access": "oc-old", "expires": 1_700_000_000_000})])
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_inactive_cli_rows_are_no_login(self):
        ctx = self.context()
        credential_db(ctx, [("opencode-go", False, {"type": "key", "key": "oc-off"})])
        self.assertIsNone(self.fetch(ctx))

    def test_legacy_auth_json(self):
        ctx = self.context(
            files={".local/share/opencode/auth.json": fixture("opencodego/auth.json")},
            routes={USAGE: fixture("opencodego/usage.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer oc-go-legacy-key")

    def test_workspace_scope_ignores_cli_login(self):
        ctx = self.context(
            config={"workspaceId": "wrk_PINNED"},
            files={".local/share/opencode/auth.json": fixture("opencodego/auth.json")},
        )
        self.assertIsNone(self.fetch(ctx))


if __name__ == "__main__":
    unittest.main()
