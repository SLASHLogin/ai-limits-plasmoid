#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""API keys reused read-only from OpenCode's credential store."""

import json
import sqlite3
import unittest

from testkit import ProviderTestCase, load

opencode = load("_opencode")
SCHEMA = ("CREATE TABLE credential (id TEXT, integration_id TEXT, label TEXT, value TEXT, connector_id TEXT, "
          "method_id TEXT, active INTEGER, time_created INTEGER, time_updated INTEGER)")


class OpenCodeKeysTest(ProviderTestCase):
    provider = ""

    def store(self, ctx, rows, name="opencode.db"):
        path = ctx.data_home / "opencode" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.execute(SCHEMA)
        for index, (integration, value, active, updated) in enumerate(rows):
            connection.execute("INSERT INTO credential VALUES (?, ?, NULL, ?, NULL, NULL, ?, 0, ?)",
                               (f"cred_{index}", integration, json.dumps(value), active, updated))
        connection.commit()
        connection.close()

    def test_keys_only_and_active_rows_first(self):
        ctx = self.context()
        self.store(ctx, [
            ("openrouter", {"type": "key", "key": "sk-or-old"}, None, 1),
            ("openrouter", {"type": "key", "key": "sk-or-active"}, 1, 0),
            ("openai", {"type": "oauth", "access": "token"}, 1, 0),
            ("deepseek", {"type": "key", "key": "sk-off"}, 0, 0),
        ])
        self.assertEqual(opencode.stored_key(ctx, "openrouter"), "sk-or-active")
        self.assertIsNone(opencode.stored_key(ctx, "openai"))
        self.assertIsNone(opencode.stored_key(ctx, "deepseek"))
        self.assertIsNone(opencode.stored_key(ctx, "mistral"))

    def test_opencode_db_moves_the_store(self):
        ctx = self.context(env={"OPENCODE_DB": "work.db"})
        self.store(ctx, [("openrouter", {"type": "key", "key": "sk-or-work"}, 1, 0)], name="work.db")
        self.assertEqual(opencode.stored_key(ctx, "openrouter"), "sk-or-work")
        self.assertIsNone(opencode.stored_key(self.context(env={"OPENCODE_DB": ":memory:"}), "openrouter"))

    def test_legacy_auth_json(self):
        ctx = self.context(files={".local/share/opencode/auth.json": {"openrouter": {"type": "api", "key": "sk-or-legacy"}}})
        self.assertEqual(opencode.stored_key(ctx, "openrouter"), "sk-or-legacy")

    def test_rejects_control_chars_and_missing_store(self):
        ctx = self.context(files={".local/share/opencode/auth.json": {"openrouter": {"type": "key", "key": "sk-bad\nkey"}}})
        self.assertIsNone(opencode.stored_key(ctx, "openrouter"))
        self.assertIsNone(opencode.stored_key(self.context(), "openrouter"))
        self.assertIsNone(opencode.stored_key(self.context(env={"OPENCODE_DB": "bad\x00.db"}), "openrouter"))

    def test_special_uri_chars_in_db_filename_open_read_only(self):
        ctx = self.context(env={"OPENCODE_DB": "my?mode=rwc#1%.db"})
        self.store(ctx, [("openrouter", {"type": "key", "key": "sk-or-special"}, 1, 0)], name="my?mode=rwc#1%.db")
        self.assertEqual(opencode.stored_key(ctx, "openrouter"), "sk-or-special")


if __name__ == "__main__":
    unittest.main()
