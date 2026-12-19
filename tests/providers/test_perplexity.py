#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture, sdk

CREDITS = "GET https://www.perplexity.ai/rest/billing/credits"
GROUPS = "GET https://console.perplexity.ai/rest/pplx-api/v2/groups"
PRIMARY = "GET https://console.perplexity.ai/rest/pplx-api/v2/groups/primary"
SANDBOX = "GET https://console.perplexity.ai/rest/pplx-api/v2/groups/sandbox"
COOKIE = "__Secure-next-auth.session-token=sess-secret; other=1"


class PerplexityTest(ProviderTestCase):
    provider = "perplexity"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credit_pools_drawn_in_billing_order(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: fixture("perplexity/credits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        credits = self.window(record, "Credits")
        self.assertEqual((credits["used"], credits["limit"]), (1000, 1000))
        self.assertTrue(credits["resetAt"].startswith("2027-01-01T00:00"))
        purchased = self.window(record, "Purchased")
        self.assertEqual((purchased["used"], purchased["limit"]), (100, 200))
        bonus = self.window(record, "Bonus")
        self.assertEqual((bonus["used"], bonus["limit"]), (0, 300))
        self.assertEqual(record["detail"], "Pro")
        # Only the session cookie is sent, not the rest of the header.
        self.assertEqual(self.transport.header(0, "Cookie"), "__Secure-next-auth.session-token=sess-secret")
        self.assertNoSecrets(record, "sess-secret")

    def test_chunked_session_cookie(self):
        chunked = "__Secure-next-auth.session-token.0=sess-; __Secure-next-auth.session-token.1=secret; other=1"
        for setup in ({"config": {"cookie": chunked}},
                      {"config": {"cookie": f"curl 'https://www.perplexity.ai/x' -H 'Cookie: {chunked}'"}},
                      {"settings": {"browserCookies": {"enabled": True}}, "browser_cookie": chunked}):
            ctx = self.context(routes={CREDITS: fixture("perplexity/credits.json")}, **setup)
            self.assertEqual(self.fetch(ctx)["state"], "ok", setup)
            self.assertEqual(self.transport.header(0, "Cookie"), "__Secure-next-auth.session-token=sess-secret")

    def test_organization_pool(self):
        data = fixture("perplexity/credits.json")
        data["org_pool_draws_cents"] = 400
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: data})
        org = self.window(self.normalized(ctx), "Organization")
        self.assertEqual((org["used"], org["limit"]), (400, 1600))

    def test_bare_token_tries_each_cookie_name(self):
        ctx = self.context(env={"PERPLEXITY_SESSION_TOKEN": "tok"})
        sent = []

        def transport(method, url, headers, body, timeout):
            sent.append(headers["Cookie"])
            if len(sent) < 3:
                return sdk.Response(401, b"{}", url=url)
            return sdk.Response(200, json.dumps(fixture("perplexity/credits.json")).encode(), url=url)

        ctx._transport = transport
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(sent, [
            "__Secure-authjs.session-token=tok",
            "authjs.session-token=tok",
            "__Secure-next-auth.session-token=tok",
        ])

    def test_rejected_cookie(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (401, {"detail": "no"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_browser_cookie_used_only_when_opted_in(self):
        routes = {CREDITS: fixture("perplexity/credits.json")}
        self.assertIsNone(self.fetch(self.context(browser_cookie=COOKIE, routes=routes)))
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie=COOKIE, routes=routes)
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_api_console_balances_for_api_only_accounts(self):
        ctx = self.context(
            config={"cookie": COOKIE, "consoleCookie": "authjs.session-token=console-secret"},
            routes={
                CREDITS: (404, fixture("perplexity/no-ubb.json")),
                GROUPS: fixture("perplexity/groups.json"),
                PRIMARY: fixture("perplexity/group-primary.json"),
                SANDBOX: fixture("perplexity/group-sandbox.json"),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([(b["label"], b["amount"]) for b in record["balances"]], [("Production", 12.35), ("Sandbox", 0)])
        self.assertEqual(self.transport.header(1, "Cookie"), "authjs.session-token=console-secret")
        self.assertNoSecrets(record, "console-secret", "sess-secret")

    def test_api_only_account_without_console_cookie(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (404, fixture("perplexity/no-ubb.json"))})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 1)

    def test_cookie_source_off(self):
        ctx = self.context(config={"cookie": COOKIE, "cookieSource": "off"})
        self.assertIsNone(self.fetch(ctx))

    def test_string_detail_on_404_does_not_crash(self):
        ctx = self.context(config={"cookie": COOKIE}, routes={CREDITS: (404, {"detail": "Not Found"})})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejects_ctl_in_console_cookie(self):
        ctx = self.context(
            config={"cookie": COOKIE, "consoleCookie": "authjs.session-token=a\r\nX-Injected: 1"},
            routes={CREDITS: (404, fixture("perplexity/no-ubb.json"))},
        )
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(len(self.transport.requests), 1)


if __name__ == "__main__":
    unittest.main()
