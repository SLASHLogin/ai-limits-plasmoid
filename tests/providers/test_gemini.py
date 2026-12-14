#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest
from urllib.parse import parse_qs

from testkit import ProviderTestCase, fixture

LOAD = "POST https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist"
QUOTA = "POST https://cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota"
PROJECTS = "GET https://cloudresourcemanager.googleapis.com/v1/projects"
TOKEN = "POST https://oauth2.googleapis.com/token"
CREDS = ".gemini/oauth_creds.json"
FUTURE_MS = 1_900_000_000_000  # 2030
PAST_MS = 1_700_000_000_000  # 2023


def id_token(**claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{payload}.sig"


def creds(expiry=FUTURE_MS, **extra):
    return {"access_token": "ya29.access", "refresh_token": "1//refresh", "token_type": "Bearer",
            "id_token": id_token(email="someone@example.invalid"), "expiry_date": expiry, **extra}


class GeminiTest(ProviderTestCase):
    provider = "gemini"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_quota_by_model_family(self):
        ctx = self.context(files={CREDS: creds()},
                           routes={LOAD: fixture("gemini/load-code-assist.json"),
                                   QUOTA: fixture("gemini/retrieve-user-quota.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Pro", "Flash", "Flash Lite"])
        pro = self.window(record, "Pro")
        self.assertAlmostEqual(pro["usedPercentage"], 55)
        self.assertTrue(pro["resetAt"].startswith("2026-12-02T03:00"))
        self.assertAlmostEqual(self.window(record, "Flash")["usedPercentage"], 10)
        self.assertAlmostEqual(self.window(record, "Flash Lite")["usedPercentage"], 20)
        self.assertEqual(record["detail"], "Paid")
        self.assertEqual(json.loads(self.transport.requests[1]["body"]), {"project": "example-project-123"})
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer ya29.access")
        self.assertNoSecrets(record, "ya29.access", "1//refresh", "someone@example.invalid")

    def test_expired_token_refreshes_in_memory_only(self):
        files = {CREDS: creds(expiry=PAST_MS),
                 "cli/oauth2.js": "const OAUTH_CLIENT_ID = 'client-123.apps.example';\n"
                                  "const OAUTH_CLIENT_SECRET = 'secret-abc';\n"}
        load = {"currentTier": {"id": "free-tier"}}
        ctx = self.context(files=files, env={},
                           routes={TOKEN: {"access_token": "ya29.fresh", "expires_in": 3599},
                                   LOAD: load, PROJECTS: {"projects": [{"projectId": "gen-lang-client-42"}]},
                                   QUOTA: fixture("gemini/retrieve-user-quota.json")})
        ctx.env["GEMINI_OAUTH2_JS_PATH"] = str(ctx.home / "cli/oauth2.js")
        before = (ctx.home / CREDS).read_text()
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Free")
        form = parse_qs(self.transport.requests[0]["body"].decode())
        self.assertEqual(form, {"client_id": ["client-123.apps.example"], "client_secret": ["secret-abc"],
                                "refresh_token": ["1//refresh"], "grant_type": ["refresh_token"]})
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer ya29.fresh")
        self.assertEqual(json.loads(self.transport.requests[3]["body"]), {"project": "gen-lang-client-42"})
        self.assertEqual((ctx.home / CREDS).read_text(), before)

    def test_rejected_refresh(self):
        ctx = self.context(files={CREDS: creds(expiry=PAST_MS)},
                           env={"GEMINI_OAUTH_CLIENT_ID": "id", "GEMINI_OAUTH_CLIENT_SECRET": "secret"},
                           routes={TOKEN: (400, {"error": "invalid_grant"})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_rejected_access_token(self):
        ctx = self.context(files={CREDS: creds()}, routes={LOAD: (401, {}), PROJECTS: (401, {}), QUOTA: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_consumer_tier_shutdown(self):
        load = {"ineligibleTiers": [{"reasonCode": "UNSUPPORTED_CLIENT", "tierId": "free-tier"}]}
        ctx = self.context(files={CREDS: creds()}, routes={LOAD: load})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("Antigravity", record["detail"])
        # A Workspace account (hd claim) is outside the shutdown.
        workspace = creds(id_token=id_token(email="a@example.invalid", hd="example.invalid"))
        load_ws = dict(load, currentTier={"id": "free-tier"})
        ctx = self.context(files={CREDS: workspace},
                           routes={LOAD: load_ws, PROJECTS: {"projects": []},
                                   QUOTA: fixture("gemini/retrieve-user-quota.json")})
        self.assertEqual(self.normalized(ctx)["detail"], "Workspace")

    def test_api_key_auth_is_unsupported(self):
        ctx = self.context(files={CREDS: creds(), ".gemini/settings.json": {"security": {"auth": {"selectedType": "gemini-api-key"}}}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
