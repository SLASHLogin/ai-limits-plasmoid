#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sqlite3
import unittest

from testkit import ProviderTestCase, fixture

PLAN_STATUS = "POST https://windsurf.com/_backend/exa.seat_management_pb.SeatManagementService/GetPlanStatus"
DB = ".config/Windsurf/User/globalStorage/state.vscdb"


def proto(name):
    return bytes.fromhex(fixture(name).strip())


class WindsurfTest(ProviderTestCase):
    provider = "windsurf"

    def make_db(self, ctx, value):
        path = ctx.home / DB
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE ItemTable (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
        connection.execute("INSERT INTO ItemTable VALUES (?, ?)", ("windsurf.settings.cachedPlanInfo", value))
        connection.commit()
        connection.close()

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_session_bundle_reads_plan_status(self):
        session = fixture("windsurf/session.json")
        ctx = self.context(config={"session": json.dumps(session)},
                           routes={PLAN_STATUS: (200, proto("windsurf/plan-status.hex"))})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["1d", "7d"])
        self.assertEqual(self.window(record, "1d")["usedPercentage"], 36)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 19)
        self.assertTrue(self.window(record, "7d")["resetAt"].startswith("2026-12-07"))
        self.assertEqual(record["detail"], "Pro")
        request = self.transport.requests[0]
        self.assertEqual(request["body"], b"\x0a\x15devin-session-example\x10\x01")
        self.assertEqual(self.transport.header(0, "x-devin-auth1-token"), "auth1_example")
        self.assertEqual(self.transport.header(0, "Content-Type"), "application/proto")
        self.assertNoSecrets(record, "devin-session-example", "auth1_example")

    def test_omitted_zero_remaining_is_an_exhausted_window(self):
        ctx = self.context(config={"session": fixture("windsurf/session.json")},
                           routes={PLAN_STATUS: (200, proto("windsurf/plan-status-exhausted.hex"))})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 100)
        self.assertEqual(self.window(record, "1d")["usedPercentage"], 90)

    def test_key_value_bundle_and_rejected_session(self):
        text = ("devin_session_token=s; devin_auth1_token=a; devin_account_id=c; devin_primary_org_id=o")
        ctx = self.context(config={"session": text}, routes={PLAN_STATUS: (401, "")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")
        self.assertEqual(self.transport.header(0, "x-devin-primary-org-id"), "o")
        ctx = self.context(config={"session": '{"devin_session_token": "only"}'})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_local_cache_message_counts(self):
        ctx = self.context()
        self.make_db(ctx, json.dumps(fixture("windsurf/cached-plan-info.json")).encode("utf-8"))
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Messages", "Flow actions"])
        messages = self.window(record, "Messages")
        self.assertEqual((messages["used"], messages["limit"]), (120, 500))
        self.assertEqual(self.window(record, "Flow actions")["used"], 300)
        self.assertEqual(record["detail"], "Pro")

    def test_local_cache_quota_in_utf16(self):
        plan = {"planName": "Free", "quotaUsage": {"dailyRemainingPercent": 75, "weeklyRemainingPercent": 50,
                                                    "dailyResetAtUnix": 1796169600, "weeklyResetAtUnix": 1796601600}}
        ctx = self.context()
        self.make_db(ctx, json.dumps(plan).encode("utf-16-le"))
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "1d")["usedPercentage"], 25)
        self.assertEqual(self.window(record, "7d")["usedPercentage"], 50)

    def test_failed_web_falls_back_to_cache(self):
        ctx = self.context(config={"session": fixture("windsurf/session.json")}, routes={PLAN_STATUS: (500, "")})
        self.make_db(ctx, json.dumps(fixture("windsurf/cached-plan-info.json")))
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.window(record, "Messages")["used"], 120)


if __name__ == "__main__":
    unittest.main()
