#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from testkit import ProviderTestCase, fixture

COMMAND = "hermes usage --provider google-ai-ultra --json"


def report(**changes):
    data = fixture("googleaiultra/usage.json")
    window_changes = changes.pop("window", {})
    data.update(changes)
    data["windows"][0].update(window_changes)
    return json.dumps(data)


class GoogleAIUltraTest(ProviderTestCase):
    provider = "googleaiultra"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_hermes(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_monthly_allowance_and_reset(self):
        ctx = self.context(commands={COMMAND: report()})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertAlmostEqual(month["usedPercentage"], 37.6)
        self.assertEqual(month["resetAt"], "2027-01-01T08:00:00+00:00")
        self.assertEqual(self.runner.calls, [COMMAND.split()])

    def test_report_without_reset(self):
        ctx = self.context(commands={COMMAND: report(window={"resets_at": None})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIsNone(record["windows"][0]["resetAt"])

    def test_cli_path_override(self):
        ctx = self.context(config={"cliPath": "/opt/hermes/bin/hermes"},
                           commands={"/opt/hermes/bin/hermes usage --provider google-ai-ultra --json": report()})
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_hermes_without_a_google_login_is_not_set_up(self):
        stderr = "No account usage available for provider google-ai-ultra: no credential is configured for it"
        ctx = self.context(commands={COMMAND: (1, "", stderr)})
        self.assertIsNone(self.fetch(ctx))

    def test_signed_out(self):
        ctx = self.context(commands={COMMAND: (1, "", "Error: not signed in to Google")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        ctx = self.context(commands={COMMAND: json.dumps({"error": "not signed in private-marker"})})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNoSecrets(record, "private-marker")

    def test_unavailable_and_malformed_reports_are_never_quota(self):
        cases = [
            json.dumps({"unavailable_reason": "private-marker", "windows": []}),
            "{broken",
            report(provider="another"),
            report(window={"used_percent": True}),
            report(window={"used_percent": 101}),
            report(window={"used_percent": "37.6"}),
            report(window={"resets_at": "invalid"}),
            report(window={"resets_at": "2026-11-01T00:00:00+00:00"}),
            report(fetched_at="2026-12-02T00:00:00+00:00"),
        ]
        for stdout in cases:
            with self.subTest(stdout=stdout[:60]):
                record = self.fetch(self.context(commands={COMMAND: stdout}))
                self.assertEqual(record["state"], "error")
                self.assertNoSecrets(record, "private-marker")

    def test_other_cli_failure(self):
        ctx = self.context(commands={COMMAND: (2, "", "Traceback: boom")})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
