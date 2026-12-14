#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture, sdk

ACTION_ID = "40447f7d32b58c622904d92f8ac01a13f4798568bd"
STALE_ID = "40" + "a" * 40
CACHE = ".cache/limit-widget/museai-action"
COOKIE = "session=session-secret"
CHUNKS = {
    "GET https://muse.ai/": fixture("museai/page.html"),
    "GET https://muse.ai/_next/static/chunks/app.js": fixture("museai/app.js"),
    "GET https://muse.ai/_next/static/chunks/loader.js": fixture("museai/loader.js"),
    "GET https://muse.ai/_next/static/chunks/settings.js": fixture("museai/settings.js"),
}


class MuseAITest(ProviderTestCase):
    provider = "museai"

    def muse(self, actions, *, cached=None, routes=None):
        """A context whose POST / answers by the Next-Action header."""
        ctx = self.context(
            config={"cookie": COOKIE},
            routes=CHUNKS if routes is None else routes,
            files={CACHE: cached + "\n"} if cached else None,
        )
        fake = self.transport
        self.posted = []

        def transport(method, url, headers, body, timeout):
            if method == "POST":
                action = headers.get("Next-Action")
                self.posted.append(action)
                fake.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body})
                answer = actions.get(action, (404, ""))
                status, payload = answer if isinstance(answer, tuple) else (200, answer)
                return sdk.Response(status, payload.encode("utf-8"), {"Content-Type": "text/x-component"}, url=url)
            return fake(method, url, headers, body, timeout)

        ctx._transport = transport
        return ctx

    def cached(self, ctx):
        return ctx.read_text(ctx.cache_home / "limit-widget" / "museai-action")

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cookie(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_cached_action_reads_weekly_usage_and_top_up(self):
        ctx = self.muse({ACTION_ID: fixture("museai/maximum.txt")}, cached=ACTION_ID, routes={})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        week = self.window(record, "7d")
        self.assertEqual(week["usedPercentage"], 3.0)
        self.assertTrue(week["resetAt"].startswith("2026-12-05T12:00:00"))
        self.assertEqual(self.window(record, "Top-up")["usedPercentage"], 25.0)
        self.assertEqual(record["detail"], "Maximum · 2.8B tokens left")
        self.assertEqual(self.posted, [ACTION_ID])
        post = self.transport.requests[0]
        self.assertEqual(post["body"], b'[{"includeAgreement": true}]')
        self.assertEqual(post["headers"]["Content-Type"], "text/plain;charset=UTF-8")
        self.assertEqual(post["headers"]["Cookie"], COOKIE)
        self.assertNoSecrets(record, "session-secret")

    def test_missing_action_is_discovered_and_cached(self):
        ctx = self.muse({ACTION_ID: fixture("museai/free.txt")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["7d"])
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 28.0)
        self.assertEqual(record["detail"], "Muse Free")
        urls = [request["url"] for request in self.transport.requests]
        self.assertIn("https://muse.ai/_next/static/chunks/settings.js", urls)
        self.assertNotIn("https://muse.ai/_next/static/chunks/other.js", urls)
        # Static chunks get no session cookie.
        chunk = next(r for r in self.transport.requests if r["url"].endswith("app.js"))
        self.assertNotIn("Cookie", chunk["headers"])
        self.assertEqual(self.cached(ctx).strip(), ACTION_ID)

    def test_stale_action_is_rediscovered(self):
        for status in (400, 404, 409):
            ctx = self.muse({STALE_ID: (status, ""), ACTION_ID: fixture("museai/free.txt")}, cached=STALE_ID)
            self.assertEqual(self.fetch(ctx)["state"], "ok", status)
            self.assertEqual(self.posted, [STALE_ID, ACTION_ID])
            self.assertEqual(self.cached(ctx).strip(), ACTION_ID)

    def test_transient_failure_keeps_the_cached_action(self):
        ctx = self.muse({ACTION_ID: (500, "")}, cached=ACTION_ID, routes={})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        self.assertEqual(self.posted, [ACTION_ID])
        self.assertEqual(self.cached(ctx).strip(), ACTION_ID)

    def test_rejected_session(self):
        ctx = self.muse({ACTION_ID: (403, "")}, cached=ACTION_ID, routes={})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_logged_out_page_is_an_expired_session(self):
        routes = dict(CHUNKS)
        routes["GET https://muse.ai/"] = fixture("museai/logged-out.html")
        ctx = self.muse({}, routes=routes)
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.posted, [])

    def test_discovery_failure_is_an_error(self):
        routes = dict(CHUNKS)
        routes["GET https://muse.ai/_next/static/chunks/settings.js"] = "nothing here"
        ctx = self.muse({}, routes=routes)
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
