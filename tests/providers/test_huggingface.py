#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture, sdk

USAGE = "GET https://huggingface.co/api/settings/billing/usage-v2"
GPU = "GET https://huggingface.co/api/spaces/zero-gpu/quota"
WHOAMI = "GET https://huggingface.co/api/whoami-v2"
BILLING = "GET https://huggingface.co/settings/billing"


class HuggingFaceTest(ProviderTestCase):
    provider = "huggingface"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_token(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_charges_and_zero_gpu_from_the_cli_token(self):
        ctx = self.context(
            files={".cache/huggingface/token": "hf_cli_secret\n"},
            routes={USAGE: fixture("huggingface/usage-v2.json"), GPU: fixture("huggingface/zero-gpu.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        gpu = self.window(record, "ZeroGPU")
        self.assertEqual((gpu["remaining"], gpu["limit"], gpu["unit"]), (60.0, 100, "percent"))
        self.assertTrue(gpu["resetAt"].startswith("2026-12-02T00:00:00"))
        # No spending limit configured: the charge is a detail, not a window.
        self.assertEqual([item["label"] for item in record["windows"]], ["ZeroGPU"])
        self.assertEqual(record["detail"], "$0.45 this month")
        self.assertIn("startDate=1796083200", self.transport.requests[0]["url"])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer hf_cli_secret")
        self.assertNoSecrets(record, "hf_cli_secret")

    def test_token_file_locations(self):
        # HF_HOME moves the token file, so the default location is no longer read.
        ctx = self.context(env={"HF_HOME": "/nonexistent-hf-home"}, files={".cache/huggingface/token": "ignored"})
        self.assertIsNone(self.fetch(ctx))
        ctx = self.context(env={"HF_TOKEN": "'hf_env'"}, routes={USAGE: fixture("huggingface/usage-v2.json"),
                                                                  GPU: (404, {})})
        self.assertEqual(self.fetch(ctx)["detail"], "$0.45 this month")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer hf_env")

    def test_spending_limit_window(self):
        usage = {"usage": {"inferenceProviders": {"usedNanoUsd": 1000000000, "includedNanoUsd": 0,
                                                  "limitNanoUsd": 4000000000}}}
        ctx = self.context(config={"apiKey": "hf"}, routes={USAGE: usage, GPU: {"base": 0, "current": 0}})
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (1.0, 4.0, "USD"))
        self.assertEqual(len(record["windows"]), 1)

    def test_prepaid_credits_with_a_matching_session(self):
        ctx = self.context(
            config={"apiKey": "hf", "cookie": "token=session-fixture"},
            routes={USAGE: fixture("huggingface/usage-v2.json"), GPU: fixture("huggingface/zero-gpu.json"),
                    WHOAMI: fixture("huggingface/whoami.json"),
                    BILLING: (200, fixture("huggingface/billing.html"), {"Content-Type": "text/html; charset=utf-8"})},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 12.345, "currency": "USD"}])
        self.assertEqual(record["detail"], "PRO · $0.45 this month")
        web = [request for request in self.transport.requests if "Cookie" in request["headers"]]
        self.assertEqual(len(web), 2)
        self.assertTrue(all("Authorization" not in request["headers"] for request in web))
        self.assertNoSecrets(record, "session-fixture")

    def test_session_for_another_user_is_ignored(self):
        other = dict(fixture("huggingface/whoami.json"), id="opaque-fixture-b")
        ctx = self.context(
            config={"apiKey": "hf", "cookie": "token=session-fixture"},
            routes={USAGE: fixture("huggingface/usage-v2.json"), GPU: (404, {}),
                    WHOAMI: fixture("huggingface/whoami.json"),
                    BILLING: (200, fixture("huggingface/billing.html"), {"Content-Type": "text/html"})},
        )
        routed = self.transport

        def transport(method, url, headers, body, timeout):
            # The session's whoami answers for a different user than the token's.
            if url.endswith("/api/whoami-v2") and "Cookie" in headers:
                return sdk.Response(200, json.dumps(other).encode(), url=url)
            return routed(method, url, headers, body, timeout)

        ctx._transport = transport
        record = self.fetch(ctx)
        self.assertEqual(record["balances"], [])
        self.assertEqual(record["detail"], "PRO · $0.45 this month")

    def test_rejected_and_unpermitted_tokens(self):
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={USAGE: (401, {})}))["state"],
                         "unauthenticated")
        self.assertEqual(self.fetch(self.context(config={"apiKey": "x"}, routes={USAGE: (403, {})}))["state"],
                         "forbidden")

    def test_changed_response_format(self):
        ctx = self.context(config={"apiKey": "x"}, routes={USAGE: {"usage": {"inferenceProviders": {"usedNanoUsd": 1}}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
