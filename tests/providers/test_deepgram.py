#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "https://api.deepgram.com/v1"
PROJECTS = f"GET {BASE}/projects"
A = f"GET {BASE}/projects/11111111-2222-3333-4444-555555555555/usage/breakdown"
B = f"GET {BASE}/projects/66666666-7777-8888-9999-000000000000/usage/breakdown"


class DeepgramTest(ProviderTestCase):
    provider = "deepgram"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_usage_summed_across_projects(self):
        ctx = self.context(
            env={"DEEPGRAM_API_KEY": "dg-secret"},
            routes={PROJECTS: fixture("deepgram/projects.json"),
                    A: fixture("deepgram/breakdown-a.json"), B: fixture("deepgram/breakdown-b.json")},
        )
        record = self.normalized(ctx)
        # Usage counters only: no allowance, so no window and no invented zero.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "128 requests · 4.2 h audio · 5,500 tokens · 1,200 TTS chars")
        self.assertEqual(self.transport.header(0, "Authorization"), "Token dg-secret")
        self.assertNoSecrets(record, "dg-secret")

    def test_configured_project_and_bare_host_url(self):
        ctx = self.context(
            config={"apiKey": "dg", "projectId": "11111111-2222-3333-4444-555555555555",
                    "apiUrl": "api.deepgram.com/v1/"},
            routes={A: fixture("deepgram/breakdown-a.json")},
        )
        self.assertEqual(self.fetch(ctx)["detail"], "120 requests · 3.5 h audio · 1,200 TTS chars")
        self.assertEqual(len(self.transport.requests), 1)

    def test_plain_http_url_fails_closed(self):
        record = self.fetch(self.context(config={"apiKey": "dg", "apiUrl": "http://localhost:8080/v1"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_and_unscoped_keys(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={PROJECTS: (401, {})}))["state"],
                         "unauthenticated")
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={PROJECTS: (403, {})}))["state"],
                         "forbidden")

    def test_rejects_dot_segment_project_id(self):
        for bad in ("..", ".", "a/b"):
            ctx = self.context(config={"apiKey": "x", "projectId": bad})
            self.assertEqual(self.fetch(ctx)["state"], "error", bad)
            self.assertEqual(self.transport.requests, [], bad)

    def test_huge_int_total_returns_error(self):
        ctx = self.context(
            config={"apiKey": "x", "projectId": "proj-1"},
            routes={"GET https://api.deepgram.com/v1/projects/proj-1/usage/breakdown": {"results": [{"requests": 10**400}]}},
        )
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
