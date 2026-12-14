#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import json
import unittest

from testkit import ProviderTestCase, fixture

PROFILE = "GET https://api.us-east.bob.ibm.com/admin/v1/profile"
TEAM_ONE = "GET https://api.us-east.bob.ibm.com/admin/v1/teams/team-one/users/user-one"
TEAM_TWO = "GET https://api.eu-de.bob.ibm.com/admin/v1/teams/team-two/users/user-two"


def jwt() -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "fixture"}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{payload}.sig"


class IBMBobTest(ProviderTestCase):
    provider = "ibmbob"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_key(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_teams_across_regions_are_summed(self):
        ctx = self.context(
            config={"apiKey": "bob-secret"},
            routes={PROFILE: fixture("ibmbob/profile.json"), TEAM_ONE: {"usage": 10}, TEAM_TWO: {"usage": 25.5}},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["remaining"]), (35.5, 200, 164.5))
        self.assertTrue(month["resetAt"].startswith("2026-12-20T00:00:00"))
        self.assertEqual(record["detail"], "Enterprise, Pro+")
        self.assertEqual(self.transport.header(0, "Authorization"), "Apikey bob-secret")
        self.assertEqual(self.transport.header(2, "x-instance-id"), "instance-two")
        self.assertEqual(self.transport.header(2, "x-team-id"), "team-two")
        self.assertNoSecrets(record, "bob-secret")

    def test_jwt_is_sent_as_bearer_and_unlimited_team_has_no_meter(self):
        profile = fixture("ibmbob/profile.json")
        profile["instances"] = profile["instances"][:1]
        del profile["instances"][0]["teams"][0]["budget_limit"]
        token = jwt()
        ctx = self.context(env={"BOBSHELL_API_KEY": token}, routes={PROFILE: profile, TEAM_ONE: {"usage": 4}})
        record = self.fetch(ctx)
        self.assertEqual(self.transport.header(0, "Authorization"), f"Bearer {token}")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "4 Bobcoins used · Pro+")

    def test_team_budget_overrides_profile_budget(self):
        profile = fixture("ibmbob/profile.json")
        profile["instances"] = profile["instances"][:1]
        ctx = self.context(config={"apiKey": "k"}, routes={PROFILE: profile, TEAM_ONE: {"usage": 12.5, "budget_limit": 80}})
        self.assertEqual(self.window(self.fetch(ctx), "Month")["limit"], 80)

    def test_untrusted_region_is_refused(self):
        profile = fixture("ibmbob/profile.json")
        profile["instances"][0]["region_domain"] = "bob.ibm.com.example.net"
        ctx = self.context(config={"apiKey": "k"}, routes={PROFILE: profile})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertEqual(len(self.transport.requests), 1)

    def test_no_teams(self):
        ctx = self.context(config={"apiKey": "k"}, routes={PROFILE: {"instances": []}})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_rejected_key(self):
        ctx = self.context(config={"apiKey": "k"}, routes={PROFILE: (403, {})})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
