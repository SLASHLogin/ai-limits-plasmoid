#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

PROBE = "POST https://fixture-res.openai.azure.com/openai/deployments/chat-mini/chat/completions"
V1 = "POST https://fixture-res.openai.azure.com/openai/v1/chat/completions"
SETUP = {"apiKey": "az-secret", "endpoint": "https://fixture-res.openai.azure.com/", "deployment": "chat-mini"}


class AzureOpenAITest(ProviderTestCase):
    provider = "azureopenai"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_reachable_deployment(self):
        ctx = self.context(config=SETUP, routes={PROBE: fixture("azureopenai/chat-completion.json")})
        record = self.normalized(ctx)
        # A status probe: no quota numbers, a successful read with a detail.
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Deployment reachable · gpt-4o-mini-2024-07-18")
        request = self.transport.requests[0]
        self.assertTrue(request["url"].endswith("?api-version=2024-10-21"))
        self.assertEqual(self.transport.header(0, "api-key"), "az-secret")
        self.assertIsNone(self.transport.header(0, "Authorization"))
        self.assertEqual(json.loads(request["body"])["max_tokens"], 1)
        self.assertNoSecrets(record, "az-secret")

    def test_environment_and_v1_api(self):
        ctx = self.context(
            env={"AZURE_OPENAI_API_KEY": "az-env", "AZURE_OPENAI_ENDPOINT": "fixture-res.openai.azure.com/openai",
                 "AZURE_OPENAI_DEPLOYMENT_NAME": "chat-mini", "AZURE_OPENAI_API_VERSION": "v1"},
            routes={V1: fixture("azureopenai/chat-completion.json")},
        )
        self.assertEqual(self.fetch(ctx)["detail"], "Deployment reachable · gpt-4o-mini-2024-07-18")
        body = json.loads(self.transport.requests[0]["body"])
        self.assertEqual((body["model"], body["max_completion_tokens"]), ("chat-mini", 64))

    def test_incomplete_setup_and_plain_http_endpoint(self):
        record = self.fetch(self.context(config={"apiKey": "az"}))
        self.assertEqual(record["state"], "error")
        record = self.fetch(self.context(config=dict(SETUP, endpoint="http://fixture-res.openai.azure.com")))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_rejected_key(self):
        ctx = self.context(config=SETUP, routes={PROBE: (401, {"error": {"code": "401"}})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_missing_deployment(self):
        ctx = self.context(config=SETUP, routes={PROBE: (404, {"error": {"code": "DeploymentNotFound"}})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("not found", record["detail"])

    def test_rejects_dot_segment_deployment(self):
        for bad in ("..", ".", "a/b"):
            ctx = self.context(config=dict(SETUP, deployment=bad))
            self.assertEqual(self.fetch(ctx)["state"], "error", bad)
            self.assertEqual(self.transport.requests, [], bad)


if __name__ == "__main__":
    unittest.main()
