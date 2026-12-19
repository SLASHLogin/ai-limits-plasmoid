#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import FIXED_NOW, ProviderTestCase, fixture

BALANCE = "GET https://fnf-api-gw.higgsfield.ai/fnf/developer/v2alpha/account/balance"
WORKSPACE = "0f8e7d6c-5b4a-4398-8776-655443322110"
VALID = {"access_token": "hf-secret", "token_type": "bearer", "expires_at": FIXED_NOW.timestamp() + 3600,
         "refresh_token": "hf-refresh"}


def session(credentials=VALID, workspace=WORKSPACE):
    files = {".config/higgsfield/credentials.json": credentials}
    if workspace is not None:
        files[".config/higgsfield/config.json"] = {"workspace_id": workspace}
    return files


class HiggsfieldTest(ProviderTestCase):
    provider = "higgsfield"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_a_cli_session(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_credits_for_the_selected_workspace(self):
        ctx = self.context(files=session(), routes={BALANCE: fixture("higgsfield/balance.json")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": 12.375, "unit": "credits"}])
        self.assertEqual(record["detail"], "Plus")
        self.assertEqual(self.transport.header(0, "Authorization"), "Bearer hf-secret")
        self.assertEqual(self.transport.header(0, "hf-workspace-id"), WORKSPACE)
        self.assertNoSecrets(record, "hf-secret", "hf-refresh", "fixture@example.invalid")

    def test_environment_overrides_the_cli_workspace(self):
        other = "11111111-2222-4333-8444-555555555555"
        ctx = self.context(files=session(), env={"HIGGSFIELD_WORKSPACE_ID": other}, routes={BALANCE: {"credits": 0}})
        record = self.fetch(ctx)
        self.assertEqual(record["balances"][0]["amount"], 0)
        self.assertEqual(self.transport.header(0, "hf-workspace-id"), other)

    def test_xdg_config_home_is_read(self):
        ctx = self.context(files={"xdg/higgsfield/credentials.json": VALID, "xdg/higgsfield/config.json": {"workspace_id": WORKSPACE}},
                           routes={BALANCE: {"credits": 3}})
        ctx.env = {"XDG_CONFIG_HOME": str(ctx.home / "xdg")}
        self.assertEqual(self.fetch(ctx)["balances"][0]["amount"], 3)

    def test_expired_session_asks_for_login(self):
        expired = dict(VALID, expires_at=FIXED_NOW.timestamp() - 1)
        record = self.fetch(self.context(files=session(expired)))
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_missing_or_invalid_workspace(self):
        self.assertEqual(self.fetch(self.context(files=session(workspace=None)))["state"], "error")
        self.assertEqual(self.fetch(self.context(files=session(workspace="invalid")))["state"], "error")

    def test_unrecognized_balance(self):
        record = self.fetch(self.context(files=session(), routes={BALANCE: {"credits": -1}}))
        self.assertEqual(record["state"], "error")

    def test_rejected_session(self):
        record = self.fetch(self.context(files=session(), routes={BALANCE: (401, {})}))
        self.assertEqual(record["state"], "unauthenticated")


if __name__ == "__main__":
    unittest.main()
