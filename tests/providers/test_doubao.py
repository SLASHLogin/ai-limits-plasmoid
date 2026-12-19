#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import hmac
import unittest

from testkit import ProviderTestCase, fixture

CODING = "POST https://open.volcengineapi.com/?Action=GetCodingPlanUsage&Version=2024-01-01"
AGENT = "POST https://open.volcengineapi.com/?Action=GetAFPUsage&Version=2024-01-01"
ARK = "POST https://ark.cn-beijing.volces.com/api/coding/v3/chat/completions"
ARKCLI = "arkcli usage plan --format json"
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
SIGNED = {"apiKey": "AKLTtestkey", "secretKey": "volc-secret"}


def expected_signature(secret: str, query: str, timestamp: str, region: str = "cn-beijing") -> str:
    """Volcengine V4, written out longhand for the fixed test clock."""
    canonical = (f"POST\n/\n{query}\ncontent-type:application/x-www-form-urlencoded; charset=utf-8\n"
                 f"host:open.volcengineapi.com\nx-content-sha256:{EMPTY_SHA}\nx-date:{timestamp}\n\n"
                 f"content-type;host;x-content-sha256;x-date\n{EMPTY_SHA}")
    scope = f"{timestamp[:8]}/{region}/ark/request"
    to_sign = f"HMAC-SHA256\n{timestamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = secret.encode()
    for part in (timestamp[:8], region, "ark", "request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


class DoubaoTest(ProviderTestCase):
    provider = "doubao"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_credentials_or_arkcli(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_arkcli_coding_and_agent_plan_windows(self):
        ctx = self.context(commands={ARKCLI: (0, fixture("doubao/arkcli-usage.json"))})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month", "Agent 5h", "Agent 7d"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 7.48)
        self.assertEqual(self.window(record, "5h")["resetAt"], "2026-12-01T15:12:07+00:00")
        self.assertEqual(self.window(record, "Month")["resetAt"], "2026-12-31T23:59:59+00:00")
        self.assertEqual(self.window(record, "Agent 7d")["usedPercentage"], 28.7)
        self.assertEqual(self.runner.calls, [["arkcli", "usage", "plan", "--format", "json"]])

    def test_arkcli_signed_out(self):
        ctx = self.context(commands={ARKCLI: (0, {"viewer": {"auth_method": "none"}, "items": []})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(commands={ARKCLI: (1, "", '{"error":{"message":"Please run arkcli auth login"}}')})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_arkcli_without_active_plan(self):
        payload = {"items": [{"product": "coding-plan", "subscribed": False, "error": "no plan"}]}
        record = self.fetch(self.context(commands={ARKCLI: (0, payload)}))
        self.assertEqual(record["state"], "error")

    def test_arkcli_path_override(self):
        ctx = self.context(config={"arkcliPath": "~/tools/arkcli"}, files={"tools/arkcli": "#!/bin/sh\n"})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        self.assertTrue(self.runner.calls[0][0].endswith("/tools/arkcli"))

    def test_signed_coding_and_agent_plan(self):
        ctx = self.context(config=SIGNED, programs=["arkcli"], routes={
            CODING: fixture("doubao/coding-plan.json"), AGENT: fixture("doubao/agent-plan.json")})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]],
                         ["5h", "7d", "Month", "Agent 5h", "Agent 7d", "Agent Month"])
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 31.25)
        self.assertEqual(self.window(record, "7d")["resetAt"], "2026-12-06T12:00:00+00:00")
        self.assertEqual(self.window(record, "Agent 5h")["usedPercentage"], 25.0)
        self.assertEqual(self.window(record, "Agent 5h")["resetAt"], "2026-12-01T16:00:00+00:00")
        self.assertEqual(self.window(record, "Agent Month")["usedPercentage"], 5.0)
        self.assertEqual(self.runner.calls, [], "configured keys win over an arkcli session")

        self.assertEqual(self.transport.header(0, "X-Date"), "20261201T120000Z")
        self.assertEqual(self.transport.header(0, "X-Content-Sha256"), EMPTY_SHA)
        signature = expected_signature("volc-secret", "Action=GetCodingPlanUsage&Version=2024-01-01",
                                       "20261201T120000Z")
        self.assertEqual(
            self.transport.header(0, "Authorization"),
            "HMAC-SHA256 Credential=AKLTtestkey/20261201/cn-beijing/ark/request, "
            f"SignedHeaders=content-type;host;x-content-sha256;x-date, Signature={signature}")
        self.assertNoSecrets(record, "AKLTtestkey", "volc-secret")

    def test_signed_region_from_environment(self):
        ctx = self.context(env={"VOLCENGINE_ACCESS_KEY_ID": "AKLTenv", "VOLC_SECRETKEY": "s",
                                "VOLCENGINE_REGION": "cn-shanghai"},
                           routes={CODING: fixture("doubao/coding-plan.json"), AGENT: (404, {})})
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        self.assertIn("/cn-shanghai/ark/request", self.transport.header(0, "Authorization"))

    def test_signed_access_denied(self):
        ctx = self.context(config=SIGNED, routes={CODING: (403, fixture("doubao/access-denied.json"))})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "forbidden")
        self.assertIn("AccessDenied", record["detail"])

    def test_signed_failure_falls_back_to_the_ark_key(self):
        headers = {"x-ratelimit-remaining-requests": "750", "x-ratelimit-limit-requests": "1000",
                   "x-ratelimit-reset-requests": "1h30m"}
        ctx = self.context(config=SIGNED, env={"ARK_API_KEY": "ark-secret"}, routes={
            CODING: (401, {}), ARK: (200, {"choices": []}, headers)})
        record = self.normalized(ctx)
        requests = self.window(record, "Requests")
        self.assertEqual((requests["used"], requests["limit"], requests["remaining"]), (250, 1000, 750))
        self.assertEqual(requests["resetAt"], "2026-12-01T13:30:00+00:00")
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer ark-secret")
        self.assertNoSecrets(record, "ark-secret")

    def test_configured_ark_key_replaces_environment_access_keys(self):
        ctx = self.context(config={"apiKey": "ark-config"},
                           env={"VOLCENGINE_ACCESS_KEY_ID": "AKLTenv", "VOLCENGINE_SECRET_KEY": "s"},
                           routes={ARK: (200, {"usage": {"total_tokens": 9}})})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "Ark key active; request limits unavailable")
        self.assertEqual(len(self.transport.requests), 1)

    def test_twice_reported_zero_remaining_is_not_trusted(self):
        headers = {"x-ratelimit-remaining-requests": "0", "x-ratelimit-limit-requests": "1000"}
        ctx = self.context(env={"DOUBAO_API_KEY": "k"}, routes={ARK: (200, {}, headers)})
        record = self.fetch(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(len(self.transport.requests), 2)

    def test_throttled_key_reports_exhausted_requests(self):
        headers = {"x-ratelimit-limit-requests": "1000"}
        ctx = self.context(env={"ARK_API_KEY": "k"}, routes={ARK: (429, {}, headers)})
        requests = self.window(self.normalized(ctx), "Requests")
        self.assertEqual((requests["used"], requests["limit"]), (1000, 1000))

    def test_rejected_ark_key(self):
        ctx = self.context(env={"ARK_API_KEY": "bad"}, routes={ARK: (401, {"error": {"message": "invalid"}})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
