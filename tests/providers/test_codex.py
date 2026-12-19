#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Codex (ChatGPT) provider module."""

from __future__ import annotations

import json
import os
import unittest

from testkit import ProviderTestCase, fixture


def nested_auth(token="not-a-real-token", account="acct", refresh=None):
    tokens = {"access_token": token, "account_id": account}
    if refresh:
        tokens["refresh_token"] = refresh
    return {"tokens": tokens}


def flat_auth(token="not-a-real-token", account="acct", refresh=None):
    data = {"access_token": token, "account_id": account, "type": "codex"}
    if refresh:
        data["refresh_token"] = refresh
    return data


class CodexTest(ProviderTestCase):
    provider = "codex"

    def test_spec(self):
        self.assertSpec()

    def test_payload_becomes_percent_windows(self):
        ctx = self.context(
            files={".codex/auth.json": nested_auth()},
            routes={f"GET {self.module.USAGE_URL}": fixture("codex/usage.json")},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        five_h = self.window(record, "5h")
        self.assertAlmostEqual(five_h["remaining"], 57.5)
        self.assertAlmostEqual(five_h["used"], 42.5)
        self.assertEqual(five_h["unit"], "percent")
        self.assertAlmostEqual(self.window(record, "7d")["remaining"], 88.0)
        self.assertNoSecrets(record, "not-a-real-token")

    def test_model_specific_spark_window_is_kept(self):
        ctx = self.context(
            files={".codex/auth.json": nested_auth()},
            routes={f"GET {self.module.USAGE_URL}": fixture("codex/usage.json")},
        )
        record = self.normalized(ctx)
        self.assertAlmostEqual(self.window(record, "Spark 7d")["remaining"], 20.0)
        self.assertAlmostEqual(self.window(record, "7d")["remaining"], 88.0)

    def test_rate_limit_is_not_reported_as_zero(self):
        ctx = self.context(
            files={".codex/auth.json": nested_auth()},
            routes={f"GET {self.module.USAGE_URL}": (429, "")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "rateLimited")
        self.assertNotIn("windows", record)

    def test_flat_login_from_cliproxyapi_is_read(self):
        ctx = self.context(
            files={".codex/auth.json": flat_auth()},
            routes={f"GET {self.module.USAGE_URL}": fixture("codex/usage.json")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer not-a-real-token")
        self.assertEqual(self.transport.header(0, "ChatGPT-Account-Id"), "acct")

    def test_refresh_keeps_hardlinked_login_in_sync(self):
        ctx = self.context(
            files={".cli-proxy-api/cliproxy.json": flat_auth(token="old-token", refresh="refresh")},
            routes={
                f"GET {self.module.USAGE_URL}": lambda m, u, h, b: (
                    (401, "") if h.get("Authorization") == "Bearer old-token" else (200, fixture("codex/usage.json"))
                ),
                f"POST {self.module.REFRESH_URL}": {"access_token": "new-token"},
            },
        )
        cliproxy = ctx.path("~/.cli-proxy-api/cliproxy.json")
        link = ctx.path("~/.codex/auth.json")
        link.parent.mkdir(parents=True, exist_ok=True)
        os.link(cliproxy, link)

        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(json.loads(cliproxy.read_text(encoding="utf-8"))["access_token"], "new-token")
        self.assertEqual(os.stat(link).st_ino, os.stat(cliproxy).st_ino)

    def test_stale_codex_login_falls_back_to_proxy_store(self):
        ctx = self.context(
            files={
                ".codex/auth.json": flat_auth(token="stale-token", refresh="reused-token"),
                ".cli-proxy-api/codex-user-plus.json": flat_auth(token="live-token", refresh="live-refresh"),
            },
            routes={
                f"POST {self.module.REFRESH_URL}": (401, {"error": {"code": "refresh_token_reused"}}),
                f"GET {self.module.USAGE_URL}": lambda m, u, h, b: (
                    (401, "") if h.get("Authorization") == "Bearer stale-token" else (200, fixture("codex/usage.json"))
                ),
            },
        )
        for rel in (".codex/auth.json", ".cli-proxy-api/codex-user-plus.json"):
            os.utime(ctx.path(f"~/{rel}"), (1_700_000_000, 1_700_000_000))

        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertIn("Bearer live-token", [r["headers"].get("Authorization") for r in self.transport.requests])

    def test_newest_codex_login_is_tried_before_the_stale_one(self):
        ctx = self.context(
            files={
                ".codex/auth.json": flat_auth(token="stale-token", refresh="reused-token"),
                ".cli-proxy-api/codex-user-plus.json": flat_auth(token="live-token", refresh="live-refresh"),
            },
            routes={f"GET {self.module.USAGE_URL}": fixture("codex/usage.json")},
        )
        os.utime(ctx.path("~/.codex/auth.json"), (1_700_000_000, 1_700_000_000))
        os.utime(ctx.path("~/.cli-proxy-api/codex-user-plus.json"), (1_700_000_001, 1_700_000_001))

        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual([r["headers"].get("Authorization") for r in self.transport.requests], ["Bearer live-token"])

    def test_refresh_writes_back_to_the_proxy_file_it_read(self):
        ctx = self.context(
            files={".cli-proxy-api/codex-user-plus.json": flat_auth(token="old-token", refresh="refresh")},
            routes={
                f"GET {self.module.USAGE_URL}": lambda m, u, h, b: (
                    (401, "") if h.get("Authorization") == "Bearer old-token" else (200, fixture("codex/usage.json"))
                ),
                f"POST {self.module.REFRESH_URL}": {"access_token": "new-token"},
            },
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        proxy = ctx.path("~/.cli-proxy-api/codex-user-plus.json")
        self.assertEqual(json.loads(proxy.read_text(encoding="utf-8"))["access_token"], "new-token")
        self.assertFalse(ctx.path("~/.codex/auth.json").exists())


if __name__ == "__main__":
    unittest.main()
