#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import os
import unittest

from testkit import ProviderTestCase, fixture

XML = ".config/JetBrains/IntelliJIdea2026.2/options/AIAssistantQuotaManager2.xml"
LOG = ".cache/JetBrains/IntelliJIdea2026.2/log/idea.log"
OLD = 1_600_000_000  # 2020: older than every log line in the fixtures


class JetBrainsTest(ProviderTestCase):
    provider = "jetbrains"

    def age(self, ctx, relative, stamp=OLD):
        os.utime(ctx.home / relative, (stamp, stamp))

    def test_spec(self):
        self.assertSpec()

    def test_not_configured(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertIsNone(self.fetch(self.context(files={".config/JetBrains/PyCharm2026.1/options/other.xml": "<a/>"})))

    def test_quota_xml(self):
        ctx = self.context(files={XML: fixture("jetbrains/AIAssistantQuotaManager2.xml")})
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"], month["remaining"]), (3, 10, 7))
        self.assertTrue(month["resetAt"].startswith("2026-12-11T17:00:30"))
        self.assertEqual(record["balances"], [{"id": "topup", "label": "Top-up", "amount": 54.9, "unit": "credits"}])
        self.assertEqual(record["detail"], "IntelliJ IDEA 2026.2")

    def test_newer_log_replaces_stale_xml(self):
        ctx = self.context(files={XML: fixture("jetbrains/AIAssistantQuotaManager2.xml"),
                                  LOG: fixture("jetbrains/idea.log")})
        self.age(ctx, XML)
        month = self.window(self.normalized(ctx), "Month")
        self.assertAlmostEqual(month["used"], 3.46495294)
        self.assertTrue(month["resetAt"].startswith("2026-12-11T17:00:30"))

    def test_older_log_keeps_xml(self):
        ctx = self.context(files={XML: fixture("jetbrains/AIAssistantQuotaManager2.xml"),
                                  LOG: fixture("jetbrains/idea.log")})
        self.age(ctx, XML, 2_000_000_000)
        self.assertEqual(self.window(self.normalized(ctx), "Month")["used"], 3)

    def test_junie_record_after_air_migration_without_xml(self):
        ctx = self.context(files={".config/JetBrains/PhpStorm2026.2/options/other.xml": "<a/>",
                                  ".cache/JetBrains/PhpStorm2026.2/log/idea.log": fixture("jetbrains/idea-air.log")})
        record = self.normalized(ctx)
        month = self.window(record, "Month")
        self.assertEqual((month["used"], month["limit"]), (2.5, 10))
        self.assertTrue(month["resetAt"].startswith("2026-12-10T17:00:32"))
        self.assertEqual(record["balances"][0]["amount"], 0.5)
        self.assertEqual(record["detail"], "PhpStorm 2026.2")

    def test_unknown_latest_log_state_falls_back_to_xml(self):
        log = fixture("jetbrains/idea.log") + (
            "2026-11-30 16:00:00,000 [1]   INFO - #c.i.m.l.c.q.QuotaManager2Impl - New quota state is: Unknown\n")
        ctx = self.context(files={XML: fixture("jetbrains/AIAssistantQuotaManager2.xml"), LOG: log})
        self.age(ctx, XML)
        self.assertEqual(self.window(self.normalized(ctx), "Month")["used"], 3)

    def test_total_balance_when_monthly_values_missing_and_custom_path(self):
        xml = ('<application><component name="AIAssistantQuotaManager2">'
               '<option name="quotaInfo" value="{&quot;current&quot;:&quot;250000&quot;,'
               '&quot;maximum&quot;:&quot;1000000&quot;}" /></component></application>')
        ctx = self.context(config={"ideBasePath": "~/custom/ide"},
                           files={"custom/ide/options/AIAssistantQuotaManager2.xml": xml})
        record = self.normalized(ctx)
        self.assertEqual(self.window(record, "Month")["used"], 2.5)
        self.assertEqual(record["balances"], [])
        self.assertEqual(record.get("detail", ""), "")

    def test_unknown_usage_is_not_reported_as_zero(self):
        xml = ('<application><component name="AIAssistantQuotaManager2">'
               '<option name="quotaInfo" value="{&quot;maximum&quot;:&quot;1000000&quot;,'
               '&quot;topUpQuota&quot;:{&quot;maximum&quot;:&quot;100000&quot;,&quot;available&quot;:&quot;50000&quot;}}" />'
               '</component></application>')
        ctx = self.context(config={"ideBasePath": "~/custom/ide"},
                           files={"custom/ide/options/AIAssistantQuotaManager2.xml": xml})
        record = self.normalized(ctx)
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"][0]["amount"], 0.5)

    def test_unreadable_quota_file(self):
        ctx = self.context(files={XML: "<application><component name='AIAssistantQuotaManager2'>"})
        self.assertEqual(self.fetch(ctx)["state"], "error")


if __name__ == "__main__":
    unittest.main()
