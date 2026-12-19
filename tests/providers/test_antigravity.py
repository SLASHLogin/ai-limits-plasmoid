#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Antigravity provider module."""

from __future__ import annotations

import json
import os
import unittest

from testkit import ProviderTestCase, fixture

RPC = "/exa.language_server_pb.LanguageServerService/GetUserStatus"
LS_CMDLINE = b"/opt/Antigravity/resources/bin/language_server\x00--app_data_dir\x00antigravity\x00"


def daemon_record(pid: int = 1001, https_port: int | None = 4443, http_port: int | None = 4080, token: str = "csrf-test"):
    return {"pid": pid, "httpsPort": https_port, "httpPort": http_port, "csrfToken": token}


def user_payload(configs):
    return {"userStatus": {"cascadeModelConfigData": {"clientModelConfigs": configs}}}


class AntigravityTest(ProviderTestCase):
    provider = "antigravity"

    def ctx_with_server(self, routes, *, record=None):
        rec = record or daemon_record()
        pid = rec["pid"]
        return self.context(
            files={".gemini/antigravity/daemon/hub.json": rec},
            alive_pids={pid},
            process_cmdlines={pid: LS_CMDLINE},
            routes=routes,
        )

    def test_spec(self):
        self.assertSpec()

    def test_not_installed_returns_none(self):
        ctx = self.context()
        self.assertIsNone(self.fetch(ctx))
        self.assertEqual(self.transport.requests, [])

    def test_explicitly_enabled_when_not_installed_is_unauthenticated(self):
        ctx = self.context(config={"enabled": True})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_installed_but_closed_is_unauthenticated(self):
        ctx = self.context(
            files={".gemini/antigravity/daemon/stale.json": daemon_record(pid=9999)},
            alive_pids=set(),
            process_cmdlines={},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)
        self.assertEqual(self.transport.requests, [])

    def test_models_fold_into_one_window_per_vendor(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": fixture("antigravity/user-status.json"),
        })
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Google AI Pro")
        self.assertTrue(record.get("independentPools"))
        # The unmetered model and the empty GPT quota say nothing, so they
        # must not become windows of their own.
        self.assertEqual([w["label"] for w in record["windows"]], ["Gemini", "Claude"])
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.transport.header(0, "X-Codeium-Csrf-Token"), "csrf-test")
        self.assertEqual(self.transport.header(0, "Connect-Protocol-Version"), "1")
        self.assertNoSecrets(record, "csrf-test")

    def test_family_shows_its_tightest_model(self):
        """A model cap must not hide behind a looser one of the same vendor."""
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": fixture("antigravity/user-status.json"),
        })
        claude = self.window(self.normalized(ctx), "Claude")
        self.assertEqual(claude["unit"], "percent")
        self.assertAlmostEqual(claude["remaining"], 60.0)
        self.assertAlmostEqual(claude["usedPercentage"], 40.0)
        self.assertEqual(claude["resetAt"], "2026-12-15T00:28:58+00:00")

    def test_quota_without_a_fraction_is_exhausted(self):
        """proto3 JSON drops a zero, so a reset with no fraction means 0 left."""
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": fixture("antigravity/user-status.json"),
        })
        gemini = self.window(self.normalized(ctx), "Gemini")
        self.assertEqual(gemini["remaining"], 0)
        # Of the exhausted models, the one that frees up first sets the reset.
        self.assertEqual(gemini["resetAt"], "2026-12-15T18:00:00+00:00")

    def test_unreachable_server_is_an_error_not_a_number(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": ConnectionError("refused"),
            f"POST http://127.0.0.1:4080{RPC}": ConnectionError("refused"),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertNotIn("windows", record)

    def test_https_failure_falls_back_to_http(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": ConnectionError("tls"),
            f"POST http://127.0.0.1:4080{RPC}": fixture("antigravity/user-status.json"),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([req["url"].split(":")[0] for req in self.transport.requests], ["https", "http"])

    def test_https_non_json_200_falls_back_to_http(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": (200, "not-json"),
            f"POST http://127.0.0.1:4080{RPC}": fixture("antigravity/user-status.json"),
        })
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([req["url"].split(":")[0] for req in self.transport.requests], ["https", "http"])

    def test_daemon_files_of_exited_and_malformed_processes_are_skipped(self):
        ctx = self.context(
            files={
                ".gemini/antigravity/daemon/live.json": daemon_record(pid=1001, https_port=4443, token="live"),
                ".gemini/antigravity/daemon/dead.json": daemon_record(pid=2002, https_port=5443, token="dead"),
                ".gemini/antigravity/daemon/bad_port.json": {"pid": 1001, "httpsPort": "4443", "csrfToken": "no-port"},
                ".gemini/antigravity/daemon/huge_pid.json": {"pid": 2 ** 40, "httpsPort": 6443, "csrfToken": "big"},
                ".gemini/antigravity/daemon/unicode.json": {"pid": 1001, "httpsPort": 7443, "csrfToken": "snow\u2603"},
            },
            alive_pids={1001},
            process_cmdlines={1001: LS_CMDLINE},
        )
        installed, servers = self.module.discover_servers(ctx)
        self.assertTrue(installed)
        self.assertEqual([s["csrfToken"] for s in servers], ["live"])

    def test_recycled_pid_of_same_user_is_skipped(self):
        """A stale daemon file whose pid now belongs to another user process is ignored."""
        files = {".gemini/antigravity/daemon/hub.json": daemon_record(pid=1001, token="reused")}
        other = self.context(files=files, alive_pids={1001}, process_cmdlines={1001: b"/usr/bin/bash\x00-l\x00"})
        self.assertEqual(self.module.discover_servers(other)[1], [])

        exited = self.context(files=files, alive_pids={1001}, process_cmdlines={1001: b""})
        self.assertEqual(self.module.discover_servers(exited)[1], [])

        no_procfs = self.context(files=files, alive_pids={1001}, process_cmdlines={1001: None})
        self.assertEqual([s["csrfToken"] for s in self.module.discover_servers(no_procfs)[1]], ["reused"])

    def test_unreadable_reset_without_a_fraction_is_unknown(self):
        """Only a reset that parses makes an omitted fraction a zero."""
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": user_payload([
                {"modelId": "gemini-a", "quotaInfo": {"resetTime": "tomorrow"}},
                {"modelId": "claude-a", "quotaInfo": {"remainingFraction": 0.5, "resetTime": "2026-12-15T00:00:00Z"}},
            ]),
        })
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["Claude"])

    def test_resets_compare_as_moments_not_strings(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": user_payload([
                {"modelId": "gemini-a", "quotaInfo": {"resetTime": "2026-12-15T01:30:00Z"}},
                {"modelId": "gemini-b", "quotaInfo": {"resetTime": "2026-12-15T02:00:00+01:00"}},
            ]),
        })
        gemini = self.window(self.normalized(ctx), "Gemini")
        self.assertEqual(gemini["resetAt"], "2026-12-15T01:00:00+00:00")

    def test_label_fallback_names_the_same_family(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": user_payload([
                {"label": "GPT-OSS 120B (Medium)", "quotaInfo": {"remainingFraction": 0.25, "resetTime": "2026-12-15T00:00:00Z"}},
            ]),
        })
        record = self.normalized(ctx)
        self.assertEqual([w["label"] for w in record["windows"]], ["GPT"])

    def test_reports_the_newest_server_s_failure(self):
        ctx = self.context(
            files={
                ".gemini/antigravity/daemon/oldest.json": daemon_record(pid=1001, https_port=2, http_port=None, token="oldest"),
                ".gemini/antigravity/daemon/newest.json": daemon_record(pid=1002, https_port=1, http_port=None, token="newest"),
            },
            alive_pids={1001, 1002},
            process_cmdlines={1001: LS_CMDLINE, 1002: LS_CMDLINE},
            routes={
                f"POST https://127.0.0.1:1{RPC}": (403, ""),
                f"POST https://127.0.0.1:2{RPC}": ConnectionError("refused"),
            },
        )
        os.utime(ctx.path("~/.gemini/antigravity/daemon/oldest.json"), (1000, 1000))
        os.utime(ctx.path("~/.gemini/antigravity/daemon/newest.json"), (2000, 2000))
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertEqual(record["detail"], "Antigravity refused the quota request")

    def test_non_object_answer_tries_the_next_server(self):
        """A reused port answering 200 with something else is not the app."""
        ctx = self.context(
            files={
                ".gemini/antigravity/daemon/reused.json": daemon_record(pid=1001, https_port=1, http_port=None, token="reused"),
                ".gemini/antigravity/daemon/live.json": daemon_record(pid=1002, https_port=2, http_port=None, token="live"),
            },
            alive_pids={1001, 1002},
            process_cmdlines={1001: LS_CMDLINE, 1002: LS_CMDLINE},
            routes={
                f"POST https://127.0.0.1:1{RPC}": (200, json.dumps([])),
                f"POST https://127.0.0.1:2{RPC}": fixture("antigravity/user-status.json"),
            },
        )
        os.utime(ctx.path("~/.gemini/antigravity/daemon/reused.json"), (2000, 2000))
        os.utime(ctx.path("~/.gemini/antigravity/daemon/live.json"), (1000, 1000))
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_answer_without_a_user_tries_the_next_server(self):
        """A signed-out server, or any other JSON object, must not end the search."""
        ctx = self.context(
            files={
                ".gemini/antigravity/daemon/signed-out.json": daemon_record(pid=1001, https_port=1, http_port=None, token="signed-out"),
                ".gemini/antigravity/daemon/live.json": daemon_record(pid=1002, https_port=2, http_port=None, token="live"),
            },
            alive_pids={1001, 1002},
            process_cmdlines={1001: LS_CMDLINE, 1002: LS_CMDLINE},
            routes={
                f"POST https://127.0.0.1:1{RPC}": {},
                f"POST https://127.0.0.1:2{RPC}": fixture("antigravity/user-status.json"),
            },
        )
        os.utime(ctx.path("~/.gemini/antigravity/daemon/signed-out.json"), (2000, 2000))
        os.utime(ctx.path("~/.gemini/antigravity/daemon/live.json"), (1000, 1000))
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_no_signed_in_server_is_unauthenticated(self):
        ctx = self.ctx_with_server({f"POST https://127.0.0.1:4443{RPC}": {}})
        self.assertEqual(self.fetch(ctx)["state"], "unauthenticated")

    def test_empty_user_status_tries_the_next_server(self):
        """A warming-up server with empty userStatus must not hide a ready one."""
        ctx = self.context(
            files={
                ".gemini/antigravity/daemon/warming.json": daemon_record(pid=1001, https_port=1, http_port=None, token="warming"),
                ".gemini/antigravity/daemon/live.json": daemon_record(pid=1002, https_port=2, http_port=None, token="live"),
            },
            alive_pids={1001, 1002},
            process_cmdlines={1001: LS_CMDLINE, 1002: LS_CMDLINE},
            routes={
                f"POST https://127.0.0.1:1{RPC}": {"userStatus": {}},
                f"POST https://127.0.0.1:2{RPC}": fixture("antigravity/user-status.json"),
            },
        )
        os.utime(ctx.path("~/.gemini/antigravity/daemon/warming.json"), (2000, 2000))
        os.utime(ctx.path("~/.gemini/antigravity/daemon/live.json"), (1000, 1000))
        self.assertEqual(self.fetch(ctx)["state"], "ok")

    def test_only_empty_user_status_is_unknown(self):
        ctx = self.ctx_with_server({f"POST https://127.0.0.1:4443{RPC}": {"userStatus": {}}})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unknown")
        self.assertEqual(record["detail"], "Antigravity returned no model quota")

    def test_plan_name_fallback_when_tier_absent(self):
        ctx = self.ctx_with_server({
            f"POST https://127.0.0.1:4443{RPC}": {
                "userStatus": {
                    "planStatus": {"planInfo": {"planName": "Pro"}},
                    "cascadeModelConfigData": {"clientModelConfigs": [
                        {"modelId": "gemini-a", "quotaInfo": {"remainingFraction": 0.5, "resetTime": "2026-12-15T00:00:00Z"}},
                    ]},
                },
            },
        })
        self.assertEqual(self.fetch(ctx)["detail"], "Antigravity Pro")


if __name__ == "__main__":
    unittest.main()
