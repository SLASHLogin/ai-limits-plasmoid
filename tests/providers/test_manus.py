#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

CREDITS = "POST https://api.manus.im/user.v1.UserService/GetAvailableCredits"


class ManusTest(ProviderTestCase):
    provider = "manus"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_refresh_and_monthly_credits(self):
        ctx = self.context(
            config={"cookie": "theme=dark; session_id=sid-secret"},
            routes={CREDITS: {"data": fixture("manus/credits.json")}},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Day", "Month"])
        day = self.window(record, "Day")
        self.assertEqual((day["remaining"], day["limit"]), (150, 300))
        self.assertTrue(day["resetAt"].startswith("2026-12-02T00:00"))
        month = self.window(record, "Month")
        self.assertEqual((month["remaining"], month["limit"]), (3200, 4000))
        self.assertEqual(record["balances"][0]["amount"], 4300)
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer sid-secret")
        self.assertNoSecrets(record, "sid-secret")

    def test_environment_token_and_legacy_reset_epoch(self):
        data = fixture("manus/credits.json")
        data["nextRefreshTime"] = 818208000  # 2026-12-06 in Apple's 2001 epoch
        ctx = self.context(env={"MANUS_SESSION_TOKEN": "raw-token"}, routes={CREDITS: data})
        record = self.normalized(ctx)
        self.assertTrue(self.window(record, "Day")["resetAt"].startswith("2026-12-06T00:00"))
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer raw-token")

    def test_rejected_session(self):
        ctx = self.context(config={"cookie": "session_id=old"}, routes={CREDITS: (401, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_error_shaped_response(self):
        ctx = self.context(config={"cookie": "session_id=x"}, routes={CREDITS: {"code": "internal", "message": "x"}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_missing_remaining_credits_do_not_invent_zero(self):
        payload = {"totalCredits": 100, "maxRefreshCredits": 50, "proMonthlyCredits": 200, "nextRefreshTime": 0}
        ctx = self.context(config={"cookie": "session_id=x"}, routes={CREDITS: payload})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])


if __name__ == "__main__":
    unittest.main()
