#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest
from datetime import datetime, timezone

from testkit import ProviderTestCase, fixture

CE = "POST https://ce.us-east-1.amazonaws.com/"
CLOUDWATCH = "POST https://monitoring.{}.amazonaws.com/"
KEYS = {"accessKeyId": "AKIAEXAMPLEKEY", "secretAccessKey": "example-secret-key", "region": "us-west-2"}
EXPORT = "aws configure export-credentials --profile work --format process"
REGION = "aws configure get region --profile work"


class BedrockTest(ProviderTestCase):
    provider = "bedrock"

    def routes(self, region="us-west-2", cost=None, metrics=None):
        return {CE: cost if cost is not None else fixture("bedrock/cost.json"),
                CLOUDWATCH.format(region): metrics if metrics is not None else fixture("bedrock/metrics.json")}

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(env={"AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "AKIA"})))
        # A default profile on disk alone does not start billed Cost Explorer requests.
        self.assertIsNone(self.fetch(self.context(files={".aws/credentials": "[default]\naws_access_key_id = A\n"})))

    def test_signature_matches_aws_test_suite(self):
        when = datetime(2015, 8, 30, 12, 36, tzinfo=timezone.utc)
        secret = "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
        cases = {
            ("GET", "https://example.amazonaws.com/"): "5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31",
            ("POST", "https://example.amazonaws.com/"): "5da7c1a2acd57cee7505fc6676e4e544621c30862966e37dddb68e92efbe5d6b",
            ("GET", "https://example.amazonaws.com/?Param2=value2&Param1=value1"):
                "b97d918cfa904a5beff61c982a1b6f458b799221646efd99d3219ec94cdf2500",
        }
        for (method, url), signature in cases.items():
            headers = self.module.sigv4_headers(
                method, url, {}, b"", access_key="AKIDEXAMPLE", secret_key=secret, session_token=None,
                region="us-east-1", service="service", when=when)
            self.assertEqual(headers["X-Amz-Date"], "20150830T123600Z")
            self.assertEqual(
                headers["Authorization"],
                "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/service/aws4_request, "
                f"SignedHeaders=host;x-amz-date, Signature={signature}")

    def test_month_spend_and_claude_activity(self):
        ctx = self.context(config=KEYS, routes=self.routes())
        record = self.normalized(ctx)
        # No budget: spend is detail, not a window.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "$40.25 this month, Claude 14d: 1.3M tokens, 1.5K requests")

        ce = self.transport.requests[0]
        body = json.loads(ce["body"])
        self.assertEqual(body["TimePeriod"], {"Start": "2026-12-01", "End": "2026-12-02"})
        self.assertEqual(body["Granularity"], "MONTHLY")
        self.assertEqual(self.transport.header(0, "X-Amz-Target"), "AWSInsightsIndexService.GetCostAndUsage")
        auth = self.transport.header(0, "Authorization")
        self.assertTrue(auth.startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLEKEY/20261201/us-east-1/ce/aws4_request"))
        self.assertIn("SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date;x-amz-target,", auth)

        watch = self.transport.requests[1]
        self.assertIn("/20261201/us-west-2/monitoring/aws4_request", self.transport.header(1, "Authorization"))
        payload = json.loads(watch["body"])
        self.assertEqual(payload["EndTime"] - payload["StartTime"], 14 * 86400)
        self.assertTrue(all("claude" in q["Expression"] for q in payload["MetricDataQueries"]))
        self.assertNoSecrets(record, "example-secret-key", "AKIAEXAMPLEKEY")

    def test_budget_window_and_session_token_from_environment(self):
        ctx = self.context(
            env={"AWS_ACCESS_KEY_ID": "AKIAENV", "AWS_SECRET_ACCESS_KEY": "env-secret", "AWS_SESSION_TOKEN": "env-session",
                 "AWS_DEFAULT_REGION": "eu-central-1", "CODEXBAR_BEDROCK_BUDGET": "100"},
            routes=self.routes("eu-central-1"),
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["currency"]), (40.25, 100, "USD"))
        self.assertEqual(month["resetAt"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(record["detail"], "Claude 14d: 1.3M tokens, 1.5K requests")
        self.assertEqual(self.transport.header(0, "X-Amz-Security-Token"), "env-session")
        self.assertIn("x-amz-security-token", self.transport.header(0, "Authorization"))
        self.assertNoSecrets(record, "env-secret", "env-session")

    def test_spend_is_cached_for_six_hours(self):
        ctx = self.context(config=KEYS, routes=self.routes())
        self.fetch(ctx)
        record = self.fetch(ctx)
        self.assertTrue(record["detail"].startswith("$40.25 this month"))
        targets = [self.transport.header(i, "X-Amz-Target") for i in range(len(self.transport.requests))]
        self.assertEqual(targets.count("AWSInsightsIndexService.GetCostAndUsage"), 1)
        cache = (ctx.cache_home / "limit-widget" / "bedrock-spend.json").read_text()
        self.assertNotIn("example-secret-key", cache)
        self.assertNotIn("AKIAEXAMPLEKEY", cache)

    def test_cloudwatch_failure_keeps_spend(self):
        routes = self.routes()
        routes[CLOUDWATCH.format("us-west-2")] = (400, {"__type": "AccessDeniedException"})
        record = self.fetch(self.context(config=KEYS, routes=routes))
        self.assertEqual(record["detail"], "$40.25 this month")

    def test_paginated_cost(self):
        first = fixture("bedrock/cost.json")
        first["NextPageToken"] = "page-2"
        pages = iter([first, {"ResultsByTime": [{"Groups": [
            {"Keys": ["Amazon Bedrock"], "Metrics": {"UnblendedCost": {"Amount": "1.75"}}}]}]}])
        ctx = self.context(config=KEYS, routes=self.routes())
        send = ctx._transport

        def answer(method, url, headers, body, timeout):
            if url.startswith("https://ce."):
                self.transport.routes[CE] = next(pages)
            return send(method, url, headers, body, timeout)

        ctx._transport = answer
        record = self.fetch(ctx)
        self.assertTrue(record["detail"].startswith("$42.00 this month"))
        self.assertEqual(json.loads(self.transport.requests[1]["body"])["NextPageToken"], "page-2")

    def test_endless_pages_stop(self):
        # Each Cost Explorer page is billed: a token that never ends stops.
        counter = iter(range(1000))
        ctx = self.context(config=KEYS, routes=self.routes())
        send = ctx._transport

        def answer(method, url, headers, body, timeout):
            if url.startswith("https://ce."):
                page = fixture("bedrock/cost.json")
                page["NextPageToken"] = f"page-{next(counter)}"
                self.transport.routes[CE] = page
            return send(method, url, headers, body, timeout)

        ctx._transport = answer
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        calls = [i for i in range(len(self.transport.requests)) if self.transport.requests[i]["url"].startswith("https://ce.")]
        self.assertLessEqual(len(calls), 20)

    def test_a_cache_stamp_without_a_zone_is_read_as_utc(self):
        ctx = self.context(config=KEYS, routes=self.routes())
        self.fetch(ctx)
        path = ctx.cache_home / "limit-widget" / "bedrock-spend.json"
        cached = json.loads(path.read_text())
        cached["fetchedAt"] = ctx.now().replace(tzinfo=None).isoformat()
        path.write_text(json.dumps(cached))
        self.assertTrue(self.fetch(ctx)["detail"].startswith("$40.25 this month"))

    def test_data_unavailable(self):
        cost = (400, {"__type": "com.amazonaws.ce#DataUnavailableException", "message": "Data is not ready"})
        record = self.fetch(self.context(config=KEYS, routes=self.routes(cost=cost)))
        self.assertEqual(record["state"], "error")
        self.assertIn("Spend unavailable", record["detail"])

    def test_rejected_credentials(self):
        cost = (400, {"__type": "UnrecognizedClientException", "message": "The security token is invalid"})
        self.assertEqual(self.fetch(self.context(config=KEYS, routes=self.routes(cost=cost)))["state"], "unauthenticated")
        denied = (400, {"__type": "AccessDeniedException"})
        self.assertEqual(self.fetch(self.context(config=KEYS, routes=self.routes(cost=denied)))["state"], "forbidden")

    def test_profile_through_aws_cli(self):
        ctx = self.context(
            env={"AWS_PROFILE": "work"},
            commands={EXPORT: fixture("bedrock/export-credentials.json"), REGION: "eu-west-1\n"},
            routes=self.routes("eu-west-1"),
        )
        record = self.fetch(ctx)
        self.assertTrue(record["detail"].startswith("$40.25 this month"))
        self.assertIn("Credential=ASIAEXAMPLEPROFILE/", self.transport.header(0, "Authorization"))
        self.assertEqual(self.transport.header(0, "X-Amz-Security-Token"), "example-profile-session")
        self.assertNoSecrets(record, "example-profile-secret", "example-profile-session")

    def test_expired_sso_profile(self):
        ctx = self.context(config={"profile": "work"}, commands={
            EXPORT: (255, "", "Error when retrieving token from sso: Token has expired and refresh failed")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_profile_from_shared_files_without_cli(self):
        ctx = self.context(
            config={"profile": "work"},
            files={
                ".aws/credentials": "[default]\naws_access_key_id = AKIADEFAULT\naws_secret_access_key = d\n\n"
                                    "[work]\naws_access_key_id = AKIAWORK\naws_secret_access_key = work-secret\n",
                ".aws/config": "[profile work]\nregion = ap-southeast-2\n",
            },
            routes=self.routes("ap-southeast-2"),
        )
        record = self.fetch(ctx)
        self.assertTrue(record["detail"].startswith("$40.25 this month"))
        self.assertIn("Credential=AKIAWORK/", self.transport.header(0, "Authorization"))

    def test_sso_profile_without_cli(self):
        ctx = self.context(config={"profile": "work"},
                           files={".aws/config": "[profile work]\nsso_session = corp\nregion = us-east-1\n"})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("AWS CLI", record["detail"])

    def test_rejects_option_like_profile(self):
        for bad in ("--endpoint-url=https://evil.invalid", "work;id"):
            ctx = self.context(config={"profile": bad}, programs=("aws",))
            record = self.fetch(ctx)
            self.assertEqual(record["state"], "error", bad)
            self.assertIn("Invalid AWS profile", record["detail"], bad)
            self.assertEqual(self.runner.calls, [], bad)


if __name__ == "__main__":
    unittest.main()
