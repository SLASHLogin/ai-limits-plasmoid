#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sqlite3
import unittest

from testkit import ProviderTestCase, fixture

US_EAST = "POST https://codewhisperer.us-east-1.amazonaws.com/"
FRANKFURT = "POST https://q.eu-central-1.amazonaws.com/"
DB = ".local/share/kiro-cli/data.sqlite3"
USAGE_V2 = 'kiro-cli chat --no-interactive /usage --v2'
USAGE = 'kiro-cli chat --no-interactive /usage'
CLI = {"cliReport": True}


class KiroTest(ProviderTestCase):
    provider = "kiro"

    def make_db(self, ctx, token="kiro-access", profile_arn=None, token_key="kirocli:odic:token"):
        path = ctx.home / DB
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE auth_kv (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value BLOB)")
        connection.execute("INSERT INTO auth_kv VALUES (?, ?)",
                           (token_key, json.dumps({"access_token": token, "refresh_token": "kiro-refresh"})))
        if profile_arn:
            connection.execute("INSERT INTO state VALUES (?, ?)",
                               ("api.codewhisperer.profile", json.dumps({"arn": profile_arn, "profileName": "x"})))
        connection.commit()
        connection.close()

    def test_a_data_directory_with_uri_characters(self):
        # '#', '?' and '%' in the path must not be read as URI syntax.
        ctx = self.context(routes={US_EAST: fixture("kiro/usage-limits.json")})
        odd = ctx.home / "kiro #1 ?100%"
        (odd).mkdir(parents=True)
        ctx.env["KIRO_DATA_DIR"] = str(odd)
        connection = sqlite3.connect(odd / "data.sqlite3")
        connection.execute("CREATE TABLE auth_kv (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute("CREATE TABLE state (key TEXT PRIMARY KEY, value BLOB)")
        connection.execute("INSERT INTO auth_kv VALUES (?, ?)",
                           ("kirocli:odic:token", json.dumps({"access_token": "kiro-access"})))
        connection.commit()
        connection.close()
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_usage_limits_api_with_overage(self):
        ctx = self.context(routes={FRANKFURT: fixture("kiro/usage-limits.json")})
        self.make_db(ctx, profile_arn="arn:aws:codewhisperer:eu-central-1:123456789012:profile/EXAMPLE")
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"]), (10000, 10000))
        self.assertTrue(month["resetAt"].startswith("2027-01-01T"))
        overage = self.window(record, "Overage")
        self.assertEqual((overage["used"], overage["limit"]), (3603.5, 10000))
        self.assertEqual(record["detail"], "Kiro Power · $144.14 overage")
        request = self.transport.requests[0]
        self.assertEqual(json.loads(request["body"]),
                         {"profileArn": "arn:aws:codewhisperer:eu-central-1:123456789012:profile/EXAMPLE"})
        self.assertEqual(self.transport.header(0, "X-Amz-Target"), "AmazonCodeWhispererService.GetUsageLimits")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer kiro-access")
        self.assertNoSecrets(record, "kiro-access", "kiro-refresh")

    def test_builder_id_without_profile_uses_us_east(self):
        ctx = self.context(routes={US_EAST: fixture("kiro/usage-limits.json")})
        self.make_db(ctx, token_key="kirocli:social:token")
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(json.loads(self.transport.requests[0]["body"]), {})

    def test_unsupported_region_never_sends_the_token(self):
        ctx = self.context(config=CLI, commands={USAGE_V2: fixture("kiro/usage-report.txt")})
        self.make_db(ctx, profile_arn="arn:aws:codewhisperer:ap-south-1:1:profile/X")
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.requests, [])

    def test_bonus_grants_fall_back_to_the_cli_report(self):
        body = fixture("kiro/usage-limits.json")
        body["usageBreakdownList"][0]["bonuses"] = [{"displayName": "Welcome", "currentUsage": 1, "usageLimit": 5}]
        ctx = self.context(config=CLI, routes={US_EAST: body}, commands={USAGE_V2: fixture("kiro/usage-report.txt")})
        self.make_db(ctx)
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual(month["usedPercentage"], 25)
        self.assertTrue(month["resetAt"].startswith("2026-12-3"))
        bonus = self.window(record, "Bonus")
        self.assertEqual((bonus["used"], bonus["limit"]), (20, 100))
        self.assertEqual(record["detail"], "Kiro Free")

    def test_cli_without_v2_flag_and_signed_out(self):
        ctx = self.context(config=CLI, commands={USAGE_V2: (2, "", "error: unexpected argument '--v2' found\n"),
                                                 USAGE: fixture("kiro/usage-report.txt")})
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.runner.calls[-1], USAGE.split(" "))
        ctx = self.context(config=CLI, commands={USAGE_V2: (1, "Not logged in. Run kiro-cli login\n")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_cli_report_is_opt_in(self):
        # The report runs as a chat session, so it never runs unasked.
        ctx = self.context(commands={USAGE_V2: fixture("kiro/usage-report.txt")})
        self.assertIsNone(self.fetch(ctx))
        self.assertEqual(self.runner.calls, [])

    def test_rejected_token_without_cli(self):
        ctx = self.context(routes={US_EAST: (403, {"message": "expired"})})
        self.make_db(ctx)
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
