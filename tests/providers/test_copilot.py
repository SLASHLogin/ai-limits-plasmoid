#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the GitHub Copilot provider module."""

from __future__ import annotations

import unittest

from testkit import ProviderTestCase, fixture


class CopilotTest(ProviderTestCase):
    provider = "copilot"

    def test_spec(self):
        self.assertSpec()

    def test_payload_becomes_a_counted_window(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (0, fixture("copilot/user.json"))})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        win = record["windows"][0]
        self.assertEqual(win["remaining"], 217)
        self.assertEqual(win["limit"], 300)
        self.assertEqual(win["unit"], "count")
        self.assertEqual(win["label"], "Premium")
        self.assertEqual(win["period"], "month")

    def test_unlimited_is_not_converted_to_a_total(self):
        payload = fixture("copilot/user.json")
        payload["quota_snapshots"]["premium_interactions"] = {"unlimited": True}
        ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertIn("unlimited", record["detail"])

    def test_missing_gh_is_unauthenticated(self):
        ctx = self.context()
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_gh_failure_is_unauthenticated(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (1, "", "not logged in")})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_invalid_json_is_error(self):
        ctx = self.context(commands={"gh api copilot_internal/user": (0, "not-json")})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_pinned_user_is_queried_with_its_own_token(self):
        """A pinned account is read even while gh's active one has no Copilot."""
        ctx = self.context(
            config={"user": "  octocat  "},
            commands={
                "gh auth token --user octocat": (0, "pinned-token\n"),
                "gh api copilot_internal/user": (0, fixture("copilot/user.json")),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(self.runner.calls[0], ["gh", "auth", "token", "--user", "octocat"])
        self.assertEqual(self.runner.calls[1], ["gh", "api", "copilot_internal/user"])
        self.assertEqual(self.runner.envs[1]["GH_TOKEN"], "pinned-token")
        self.assertEqual(record["windows"][0]["remaining"], 217)

    def test_pinned_user_not_logged_in_is_unauthenticated(self):
        ctx = self.context(
            config={"user": "octocat"},
            commands={"gh auth token --user octocat": (1, "", "no oauth token found for octocat")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("octocat", record["detail"])

    def test_pinned_user_with_rejected_token_names_the_user(self):
        ctx = self.context(
            config={"user": "octocat"},
            commands={
                "gh auth token --user octocat": (0, "revoked-token\n"),
                "gh api copilot_internal/user": (1, "", "HTTP 401: Bad credentials"),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(record["detail"], "Run gh auth login for octocat to read Copilot usage")

    def test_pinned_user_token_timeout_is_error(self):
        ctx = self.context(config={"user": "octocat"}, programs=["gh"])
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")

    def test_blank_or_non_string_user_is_ignored(self):
        for value in ("", "   ", 42, None, ["octocat"]):
            ctx = self.context(
                config={"user": value},
                commands={"gh api copilot_internal/user": (0, fixture("copilot/user.json"))},
            )
            record = self.normalized(ctx)
            self.assertEqual(self.runner.calls, [["gh", "api", "copilot_internal/user"]], value)
            self.assertIsNone(self.runner.envs[0], value)
            self.assertEqual(record["state"], "ok", value)

    def test_account_without_access_names_the_account(self):
        payload = fixture("copilot/user.json")
        payload.update({"quota_snapshots": None, "access_type_sku": "no_access", "login": "octocat"})
        ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)
        self.assertEqual(record["detail"], "GitHub account octocat has no Copilot access")

    def test_account_without_access_without_login_uses_generic_subject(self):
        payload = fixture("copilot/user.json")
        payload.update({"quota_snapshots": None, "access_type_sku": "no_access", "login": ""})
        ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unknown")
        self.assertEqual(record["detail"], "This GitHub account has no Copilot access")

    def test_overage_shows_as_exhausted_not_unknown(self):
        payload = fixture("copilot/user.json")
        payload["quota_snapshots"]["premium_interactions"]["remaining"] = -12
        ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"][0]["remaining"], 0)
        self.assertEqual(record["windows"][0]["limit"], 300)

    def test_non_finite_remaining_is_unknown(self):
        for value in (float("nan"), float("inf"), float("-inf"), True):
            payload = fixture("copilot/user.json")
            payload["quota_snapshots"]["premium_interactions"]["remaining"] = value
            ctx = self.context(commands={"gh api copilot_internal/user": (0, payload)})
            record = self.fetch(ctx)
            self.assertEqual(record["state"], "unknown", value)
            self.assertNotIn("windows", record)


if __name__ == "__main__":
    unittest.main()
