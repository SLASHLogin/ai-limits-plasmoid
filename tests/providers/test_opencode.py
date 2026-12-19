#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture, load

opencode = load("opencode")

ORGS = "GET https://opencode.ai/console/api/orgs"
STATUS = "GET https://opencode.ai/console/api/go/status"
CURRENT = "GET https://opencode.ai/console/api/orgs/current"
BILLING = "GET https://opencode.ai/console/api/billing/status"
SUMMARY = "GET https://opencode.ai/console/api/usage/summary?range=30d"
CONSOLE = "__Host-console_session=console-secret"
LEGACY = "auth=legacy-secret"


def server(method, server_id, args):
    if method == "GET":
        return "GET " + opencode.server_url(server_id, args)
    return "POST https://opencode.ai/_server"


WORKSPACES = server("GET", opencode.WORKSPACES_SERVER_ID, None)
SUBSCRIPTION = server("GET", opencode.SUBSCRIPTION_SERVER_ID, ["wrk_LEGACY1"])
LEGACY_BILLING = server("GET", opencode.BILLING_SERVER_ID, ["wrk_LEGACY1"])


class OpenCodeTest(ProviderTestCase):
    provider = "opencode"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_console_quota(self):
        ctx = self.context(
            config={"cookie": f"Cookie: {CONSOLE}; _ga=tracking"},
            routes={ORGS: fixture("opencode/orgs.json"), STATUS: fixture("opencode/go-status.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(self.window(record, "5h")["used_percentage"], 25.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T15:00:00+00:00")
        self.assertEqual(self.window(record, "7d")["used_percentage"], 40.0)
        # Only the session cookie travels, scoped to the first workspace.
        self.assertEqual(self.transport.header(0, "Cookie"), CONSOLE)
        self.assertIsNone(self.transport.header(0, "x-org-id"))
        self.assertEqual(self.transport.header(1, "x-org-id"), "wrk_TEST123")
        self.assertNoSecrets(self.normalized(self.context(
            config={"cookie": CONSOLE},
            routes={ORGS: fixture("opencode/orgs.json"), STATUS: fixture("opencode/go-status.json")},
        )), "console-secret")

    def test_workspace_override_skips_lookup(self):
        ctx = self.context(
            config={"cookie": CONSOLE},
            env={"CODEXBAR_OPENCODE_WORKSPACE_ID": "https://opencode.ai/console/wrk_PINNED/go"},
            routes={STATUS: fixture("opencode/go-status.json")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "x-org-id"), "wrk_PINNED")

    def test_console_pay_as_you_go_spend_and_balance(self):
        ctx = self.context(
            config={"cookie": CONSOLE},
            routes={
                ORGS: fixture("opencode/orgs.json"),
                STATUS: (200, "null"),
                CURRENT: fixture("opencode/org-current-payg.json"),
                BILLING: fixture("opencode/billing-status.json"),
                SUMMARY: fixture("opencode/usage-summary.json"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$12.35 last 30 days")
        self.assertAlmostEqual(record["balances"][0]["amount"], 27.86781005)
        self.assertEqual(record["balances"][0]["currency"], "USD")

    def test_console_rejects_go_workspace_without_quota(self):
        ctx = self.context(
            config={"cookie": CONSOLE},
            routes={ORGS: fixture("opencode/orgs.json"), STATUS: (200, {"access": None}),
                    CURRENT: {"hasGoSubscription": True}},
        )
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_legacy_cookie_uses_server_functions(self):
        ctx = self.context(
            config={"cookie": LEGACY},
            routes={
                WORKSPACES: fixture("opencode/legacy-workspaces.txt"),
                SUBSCRIPTION: fixture("opencode/legacy-subscription.txt"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.window(record, "5h")["used_percentage"], 17.0)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T13:39:04+00:00")
        self.assertEqual(self.window(record, "7d")["used_percentage"], 75.0)
        self.assertEqual(self.transport.header(1, "X-Server-Id"), opencode.SUBSCRIPTION_SERVER_ID)
        self.assertEqual(self.transport.header(1, "Referer"), "https://opencode.ai/workspace/wrk_LEGACY1/billing")

    def test_legacy_pay_as_you_go_billing(self):
        ctx = self.context(
            config={"cookie": LEGACY},
            routes={
                WORKSPACES: fixture("opencode/legacy-workspaces.txt"),
                SUBSCRIPTION: fixture("opencode/legacy-subscription-null.txt"),
                LEGACY_BILLING: fixture("opencode/legacy-billing.txt"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (15.0, 20, "USD"))
        self.assertEqual(record["balances"][0]["amount"], 12.5)

    def test_console_failure_falls_back_to_legacy_session(self):
        ctx = self.context(
            config={"cookie": f"{CONSOLE}; {LEGACY}"},
            routes={
                ORGS: (500, {"message": "boom"}),
                WORKSPACES: fixture("opencode/legacy-workspaces.txt"),
                STATUS: (503, ""),
                SUBSCRIPTION: fixture("opencode/legacy-subscription.txt"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.window(record, "7d")["used_percentage"], 75.0)

    def test_rejected_console_session(self):
        ctx = self.context(config={"cookie": CONSOLE}, routes={ORGS: (401, {"error": "unauthorized"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_signed_out_legacy_page(self):
        ctx = self.context(config={"cookie": LEGACY}, routes={WORKSPACES: "<html>Sign in to continue</html>"})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_browser_cookie_when_opted_in(self):
        ctx = self.context(
            settings={"browserCookies": {"enabled": True}},
            browser_cookie=CONSOLE,
            routes={ORGS: fixture("opencode/orgs.json"), STATUS: fixture("opencode/go-status.json")},
        )
        self.assertEqual(self.normalized(ctx)["state"], "ok")


if __name__ == "__main__":
    unittest.main()
