#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://dapi.cosmicjs.com/v3/projects/usage"


class CosmicTest(ProviderTestCase):
    provider = "cosmic"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_token(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_missing_project_is_a_visible_hint(self):
        record = self.fetch(self.context(config={"apiKey": "pat-secret"}))
        self.assertEqual(record["state"], "error")
        self.assertIn("projectId", record["detail"])

    def test_input_and_output_allowances(self):
        ctx = self.context(config={"apiKey": "pat-secret", "projectId": "proj-1"}, routes={USAGE: fixture("cosmic/usage.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual((self.window(record, "Input")["used"], self.window(record, "Input")["limit"]), (75000, 300000))
        self.assertEqual((self.window(record, "Output")["used"], self.window(record, "Output")["limit"]), (150000, 1500000))
        self.assertEqual(self.transport.requests[0]["url"], "https://dapi.cosmicjs.com/v3/projects/usage?project_id=proj-1")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer pat-secret")
        self.assertEqual(self.transport.header(0, "Origin"), "https://app.cosmicjs.com")
        self.assertNoSecrets(record, "pat-secret")

    def test_environment_and_unlimited_allowance(self):
        body = {"usage": {"ai": {"input_tokens": 10, "output_tokens": 20}}, "plan_info": {"ai_tokens": {"max_input": "unlimited"}}}
        ctx = self.context(env={"COSMIC_TOKEN": "pat-env", "COSMIC_PROJECT_ID": "proj-2"}, routes={USAGE: body})
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Tokens used: 10 in, 20 out")

    def test_invalid_counter_is_an_error(self):
        body = {"usage": {"ai": {"input_tokens": -4}}}
        ctx = self.context(config={"apiKey": "pat", "projectId": "p"}, routes={USAGE: body})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_token(self):
        ctx = self.context(config={"apiKey": "bad", "projectId": "p"}, routes={USAGE: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
