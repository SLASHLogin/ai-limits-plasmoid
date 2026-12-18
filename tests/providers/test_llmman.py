#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture, load

NODE = "GET http://127.0.0.1:17434/llmman/node"


class LLMManTest(ProviderTestCase):
    provider = "llmman"

    def test_spec(self):
        self.assertSpec()

    def test_not_set_up_without_cli_or_config(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_daemon_address_rules(self):
        daemon_url = load("llmman").daemon_url
        self.assertEqual(daemon_url("localhost"), "http://localhost:17434")
        self.assertEqual(daemon_url("0.0.0.0:18000"), "http://127.0.0.1:18000")
        self.assertEqual(daemon_url("http://192.168.1.7/v1/"), "http://192.168.1.7")
        self.assertEqual(daemon_url("https://llm.example.test"), "https://llm.example.test")
        self.assertIsNone(daemon_url("http://llm.example.test"))
        self.assertIsNone(daemon_url("http://127.0.0.1:17434/?probe=1"))
        self.assertIsNone(daemon_url("http://user:pw@127.0.0.1"))

    def test_loaded_model_memory(self):
        ctx = self.context(programs=["llmman"], routes={NODE: fixture("llmman/node.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        memory = self.window(record, "Memory")
        self.assertEqual(memory["remaining"], 75.0)
        self.assertIsNone(memory["resetAt"])
        self.assertEqual(record["detail"], "2 models loaded · 10.0 GB of 40.0 GB")
        self.assertIsNone(self.transport.header(0, "Authorization"))

    def test_key_and_host_from_environment(self):
        node = fixture("llmman/node.json")
        node["memory"] = 0
        node["loaded"] = {}
        ctx = self.context(env={"LLMMAN_HOST": "localhost:18000", "LLMMAN_API_KEY": "llmman-secret"},
                           routes={"GET http://localhost:18000/llmman/node": node})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "0 models loaded · 0 B")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer llmman-secret")
        self.assertNoSecrets(record, "llmman-secret")

    def test_key_required(self):
        ctx = self.context(config={"enabled": True}, routes={NODE: (401, "")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("apiKey", record["detail"])

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={NODE: (403, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_daemon_not_running(self):
        ctx = self.context(programs=["llmman"], routes={NODE: OSError("refused")})
        self.assertIn("llmman serve", self.fetch(ctx)["detail"])


if __name__ == "__main__":
    unittest.main()
