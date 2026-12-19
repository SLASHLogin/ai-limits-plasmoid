#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Claude Code provider module."""

from __future__ import annotations

import json
import os
import unittest

from testkit import FIXED_NOW, ProviderTestCase, fixture


class ClaudeTest(ProviderTestCase):
    provider = "claude"

    def test_spec(self):
        self.assertSpec()

    def test_payload_becomes_percent_windows(self):
        ctx = self.context(
            env={"CLAUDE_CODE_OAUTH_TOKEN": "not-a-real-token"},
            routes={f"GET {self.module.USAGE_URL}": fixture("claude/usage.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertAlmostEqual(self.window(record, "5h")["remaining"], 75.0)
        self.assertAlmostEqual(self.window(record, "7d")["remaining"], 92.0)
        self.assertEqual(self.transport.header(0, "anthropic-beta"), self.module.OAUTH_BETA)
        self.assertNoSecrets(record, "not-a-real-token")

    def test_per_model_weekly_window_is_kept(self):
        ctx = self.context(
            env={"CLAUDE_CODE_OAUTH_TOKEN": "not-a-real-token"},
            routes={f"GET {self.module.USAGE_URL}": fixture("claude/usage.json")},
        )
        record = self.normalized(ctx)
        self.assertAlmostEqual(self.window(record, "Opus 7d")["remaining"], 37.0)

    def test_expired_login_is_not_a_number(self):
        ctx = self.context(
            env={"CLAUDE_CODE_OAUTH_TOKEN": "not-a-real-token"},
            routes={f"GET {self.module.USAGE_URL}": (401, "")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)

    def test_out_of_range_utilization_is_rejected_not_clamped(self):
        ctx = self.context(
            env={"CLAUDE_CODE_OAUTH_TOKEN": "not-a-real-token"},
            routes={f"GET {self.module.USAGE_URL}": {
                "five_hour": {"utilization": -5, "resets_at": "2026-12-01T17:00:00Z"},
                "seven_day": {"utilization": 150, "resets_at": "2026-12-08T00:00:00Z"},
            }},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)

    def test_expired_stored_token_refreshes_under_lock_and_persists_privately(self):
        creds_rel = ".claude/.credentials.json"
        creds = {
            "claudeAiOauth": {
                "accessToken": "old-tok",
                "refreshToken": "old-ref",
                "expiresAt": int(FIXED_NOW.timestamp() * 1000) - 5_000,
                "subscriptionType": "max",
            }
        }
        ctx = self.context(
            files={creds_rel: creds},
            routes={
                f"POST {self.module.TOKEN_URL}": {
                    "access_token": "new-tok",
                    "refresh_token": "new-ref",
                    "expires_in": 3600,
                },
                f"GET {self.module.USAGE_URL}": fixture("claude/usage.json"),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Claude Max")
        self.assertEqual(self.transport.header(1, "Authorization"), "Bearer new-tok")
        stored_path = ctx.path(f"~/{creds_rel}")
        stored = json.loads(stored_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["claudeAiOauth"]["accessToken"], "new-tok")
        self.assertEqual(stored["claudeAiOauth"]["refreshToken"], "new-ref")
        self.assertEqual(os.stat(stored_path).st_mode & 0o777, 0o600)
        self.assertNoSecrets(record, "old-tok", "old-ref", "new-tok", "new-ref")

    def test_statusline_cache_is_fallback_when_no_login_exists(self):
        cache = {
            "providers": {
                "claude": {
                    "windows": [{"id": "five_hour", "label": "5h", "unit": "percent", "remaining": 80, "limit": 100}],
                    "fetchedAt": "2026-12-01T11:30:00+00:00",
                }
            }
        }
        ctx = self.context(files={".config/limit-widget/claude-limits.json": cache})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "stale")
        self.assertEqual(record["remaining"], 80)
        self.assertIn("30 min old", record["detail"])


if __name__ == "__main__":
    unittest.main()
