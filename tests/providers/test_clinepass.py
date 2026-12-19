#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "GET https://api.cline.bot/api/v1/users/me/plan/usage-limits"
SESSION_FILE = ".cline/data/settings/providers.json"


class ClinePassTest(ProviderTestCase):
    provider = "clinepass"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_api_key_reads_three_windows(self):
        ctx = self.context(config={"apiKey": "cline-secret"}, routes={USAGE: fixture("clinepass/usage-limits.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["5h", "7d", "Month"])
        self.assertEqual(self.window(record, "5h")["usedPercentage"], 12.5)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 34)
        self.assertEqual(self.window(record, "Month")["usedPercentage"], 56.75)
        self.assertIsNone(self.window(record, "Month")["resetAt"])
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer cline-secret")
        self.assertNoSecrets(record, "cline-secret")

    def test_cline_auth_session_is_a_workos_bearer(self):
        session = {"providers": {"cline": {"settings": {"apiKey": "old-key", "auth": {"accessToken": "sess-123"}}}}}
        ctx = self.context(files={SESSION_FILE: session}, routes={USAGE: fixture("clinepass/usage-limits.json")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer workos:sess-123")

    def test_session_api_key_and_path_override(self):
        session = {"providers": {"cline": {"settings": {"auth": {"apiKey": "file-key"}}}}}
        ctx = self.context(env={"CLINE_DIR": "/nonexistent"}, files={SESSION_FILE: session})
        self.assertIsNone(self.fetch(ctx))
        ctx = self.context(env={"CLINEPASS_API_KEY": "env-key"}, files={SESSION_FILE: session},
                           routes={USAGE: fixture("clinepass/usage-limits.json")})
        self.fetch(ctx)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer env-key")

    def test_rejected_credential(self):
        ctx = self.context(config={"apiKey": "bad"}, routes={USAGE: (403, {"error": "no"})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("cline auth", record["detail"])

    def test_unsuccessful_payload(self):
        ctx = self.context(config={"apiKey": "k"}, routes={USAGE: {"success": False}})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
