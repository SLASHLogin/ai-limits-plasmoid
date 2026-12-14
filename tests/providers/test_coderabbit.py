#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import unittest

from testkit import ProviderTestCase, fixture

USAGE = "/usr/bin/coderabbit usage"


class CodeRabbitTest(ProviderTestCase):
    provider = "coderabbit"

    def test_spec(self):
        self.assertSpec()

    def test_not_configured_without_the_cli(self):
        self.assertIsNone(self.fetch(self.context()))

    def test_review_count_and_period_reset(self):
        ctx = self.context(programs=["coderabbit"], commands={USAGE: fixture("coderabbit/usage.txt")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["detail"], "25 reviews this period · resets 2026-12-31")
        self.assertNoSecrets(record, "example-user", "Example Org")
        self.assertEqual(self.runner.calls, [["/usr/bin/coderabbit", "usage"]])

    def test_signed_out_cli(self):
        ctx = self.context(
            programs=["coderabbit"],
            commands={USAGE: (1, "", "Not authenticated. Run coderabbit auth login.")},
        )
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_metadata_alone_is_a_parse_error(self):
        ctx = self.context(programs=["coderabbit"], commands={USAGE: "Plan: Pro\nUser: someone\n"})
        self.assertEqual(self.fetch(ctx)["state"], "error")

    def test_cli_path_override(self):
        ctx = self.context(
            config={"cliPath": "~/tools/coderabbit"},
            files={"tools/coderabbit": "#!/bin/sh\n"},
        )
        path = str(ctx.path("~/tools/coderabbit"))
        os.chmod(path, 0o755)
        self.runner.commands[f"{path} usage"] = "Plan : Pro\nYour reviews : 1\n"
        record = self.fetch(ctx)
        self.assertEqual(record["detail"], "Pro · 1 review this period")

    def test_invalid_override_is_an_error(self):
        ctx = self.context(env={"CODERABBIT_CLI_PATH": "/nonexistent/coderabbit"}, programs=["coderabbit"])
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
