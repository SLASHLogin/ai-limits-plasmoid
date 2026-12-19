#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from urllib.parse import parse_qs, urlsplit

from testkit import ProviderTestCase, fixture

TOKEN = "POST https://oauth2.googleapis.com/token"
SERIES = "GET https://monitoring.googleapis.com/v3/projects/example-project/timeSeries"
ADC = ".config/gcloud/application_default_credentials.json"
GCLOUD_CONFIG = ".config/gcloud/configurations/config_default"


class VertexAITest(ProviderTestCase):
    provider = "vertexai"

    def context_for(self, usage, limits, *, files=None, **kwargs):
        ctx = self.context(
            files={ADC: fixture("vertexai/adc-user.json"), GCLOUD_CONFIG: "[core]\nproject = example-project\n",
                   **(files or {})},
            routes={TOKEN: fixture("vertexai/token.json"), SERIES: (200, {})},
            **kwargs,
        )
        # Answer usage and limit queries from their own fixture.
        transport = self.transport
        original = transport.__call__

        def answer(method, url, headers, body, timeout):
            if url.startswith("https://monitoring.googleapis.com/"):
                query = parse_qs(urlsplit(url).query)
                transport.routes[SERIES] = limits if "quota/limit" in query["filter"][0] else usage
            return original(method, url, headers, body, timeout)

        ctx._transport = answer
        return ctx

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_adc(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_not_configured_with_unusable_adc(self):
        self.assertIsNone(self.fetch(self.context(files={ADC: {"type": "authorized_user"}})))

    def test_highest_matched_quota(self):
        ctx = self.context_for(fixture("vertexai/usage.json"), fixture("vertexai/limits.json"))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        quota = self.window(record, "Quota")
        # 30 of 80 generate-content requests beats 5 of 100 regional engines.
        self.assertEqual(quota["usedPercentage"], 37.5)
        refresh = self.transport.requests[0]
        self.assertIn(b"grant_type=refresh_token", refresh["body"])
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer ya29.example-access")
        query = parse_qs(urlsplit(self.transport.requests[1]["url"]).query)
        self.assertEqual(query["interval.startTime"], ["2026-11-30T12:00:00Z"])
        self.assertEqual(query["aggregation.perSeriesAligner"], ["ALIGN_MAX"])
        self.assertIn('resource.label.service="aiplatform.googleapis.com"', query["filter"][0])
        self.assertNoSecrets(record, "ya29.example-access", "example-refresh-token", "example-client-secret")

    def test_unexpired_token_skips_refresh_and_env_project(self):
        adc = fixture("vertexai/adc-user.json")
        adc.update({"access_token": "ya29.cached", "token_expiry": "2026-12-01T13:00:00Z"})
        ctx = self.context(
            files={ADC: adc},
            env={"GOOGLE_CLOUD_PROJECT": "example-project"},
            routes={SERIES: {"timeSeries": []}},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "No Vertex AI quota usage in the last 24h")
        self.assertEqual(len(self.transport.requests), 2)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ya29.cached")

    def test_unnamed_usage_does_not_guess_between_limits(self):
        usage = fixture("vertexai/usage.json")
        usage["timeSeries"] = usage["timeSeries"][1:]
        limits = fixture("vertexai/limits.json")
        second = dict(limits["timeSeries"][1])
        second["metric"] = {"labels": {"limit_name": "Other", "quota_metric":
                                       "aiplatform.googleapis.com/reasoning_engine_service_entities"}}
        limits["timeSeries"].append(second)
        record = self.fetch(self.context_for(usage, limits))
        self.assertEqual(record["state"], "ok")

    def test_pagination_stops_on_a_repeated_token(self):
        page = fixture("vertexai/usage.json")
        page["nextPageToken"] = "page-2"
        limits = fixture("vertexai/limits.json")
        limits["nextPageToken"] = "page-2"
        record = self.fetch(self.context_for(page, limits))
        self.assertEqual(record["state"], "ok")
        urls = [r["url"] for r in self.transport.requests if "monitoring" in r["url"]]
        self.assertEqual(len(urls), 4)
        self.assertEqual(sum("pageToken=page-2" in url for url in urls), 2)

    def test_expired_refresh_token(self):
        ctx = self.context(files={ADC: fixture("vertexai/adc-user.json"), GCLOUD_CONFIG: "project = p\n"},
                           routes={TOKEN: (400, {"error": "invalid_grant"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_monitoring_access(self):
        ctx = self.context(files={ADC: fixture("vertexai/adc-user.json"), GCLOUD_CONFIG: "project = example-project\n"},
                           routes={TOKEN: fixture("vertexai/token.json"), SERIES: (403, {"error": {}})})
        self.assertEqual(self.fetch(ctx)["state"], "forbidden")

    def test_missing_project(self):
        ctx = self.context(files={ADC: fixture("vertexai/adc-user.json")}, routes={TOKEN: fixture("vertexai/token.json")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("gcloud config set project", record["detail"])

    def test_service_account_uses_gcloud_token(self):
        adc = {"type": "service_account", "client_email": "bot@example-project.iam.gserviceaccount.com",
               "private_key": "placeholder-key-material",
               "project_id": "example-project"}
        ctx = self.context(
            files={".config/sa.json": adc},
            env={"GOOGLE_APPLICATION_CREDENTIALS": "~/.config/sa.json"},
            commands={"gcloud auth application-default print-access-token": "ya29.sa-token\n"},
            routes={SERIES: {"timeSeries": []}},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ya29.sa-token")

    def test_gcloud_is_told_which_credentials_file(self):
        # A service account named only in providers.json must reach gcloud.
        adc = {"type": "service_account", "client_email": "bot@example.iam.gserviceaccount.com",
               "private_key": "placeholder-key-material", "project_id": "example-project"}
        ctx = self.context(
            config={"credentialsFile": "~/keys/sa.json"},
            files={"keys/sa.json": adc},
            commands={"gcloud auth application-default print-access-token": "ya29.sa-token\n"},
            routes={SERIES: {"timeSeries": []}},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.runner.envs[0]["GOOGLE_APPLICATION_CREDENTIALS"], str(ctx.home / "keys/sa.json"))

    def test_service_account_without_gcloud(self):
        adc = {"client_email": "bot@example.iam.gserviceaccount.com", "private_key": "k"}
        record = self.fetch(self.context(files={ADC: adc}))
        self.assertEqual(record["state"], "error")

    def test_rejects_traversal_project_and_active_config(self):
        adc = {"client_id": "id", "client_secret": "sec", "refresh_token": "r",
               "access_token": "ya29.tok", "token_expiry": "2030-01-01T00:00:00Z"}
        ctx = self.context(config={"projectId": "proj/../../other"}, files={ADC: adc})
        self.assertEqual(self.fetch(ctx)["state"], "error")
        self.assertEqual(self.transport.requests, [])
        ctx = self.context(files={
            ADC: adc,
            ".config/gcloud/active_config": "x/../../escape",
            ".config/gcloud/configurations/config_x/keep": "",
            ".config/gcloud/escape": "[core]\nproject = evil-project\n",
            ".config/gcloud/configurations/config_default": "[core]\nproject = example-project\n",
        }, routes={SERIES: {"timeSeries": []}})
        self.assertEqual(self.fetch(ctx)["state"], "ok")


if __name__ == "__main__":
    unittest.main()
