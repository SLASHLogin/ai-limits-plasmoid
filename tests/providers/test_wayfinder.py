#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

from testkit import ProviderTestCase, fixture

BASE = "http://127.0.0.1:8088"


def routes(base=BASE, **overrides):
    answers = {
        f"GET {base}/healthz": fixture("wayfinder/healthz.json"),
        f"GET {base}/router/models": fixture("wayfinder/models.json"),
        f"GET {base}/v1/savings": fixture("wayfinder/savings.json"),
    }
    answers.update(overrides)
    return answers


class WayfinderTest(ProviderTestCase):
    provider = "wayfinder"

    def test_spec(self):
        self.assertSpec()

    def test_not_set_up_without_cli_or_config(self):
        self.assertIsNone(self.fetch(self.context()))
        self.assertEqual(self.transport.requests, [])

    def test_health_and_savings_from_default_gateway(self):
        ctx = self.context(programs=["wayfinder-router"], routes=routes())
        record = self.normalized(ctx)
        # No quota: the gateway reports savings, so the row has no window.
        self.assertEqual(record["windows"], [])
        self.assertEqual(record["balances"], [])
        self.assertEqual(record["detail"], "Degraded, 1 key missing · 1,400 requests/30d · saved $5.69 (61.5%)")
        self.assertEqual(record["url"], f"{BASE}/router")
        self.assertIn("period=30d", self.transport.requests[2]["url"])

    def test_unpriced_savings_on_configured_gateway(self):
        base = "http://localhost:9191/wayfinder"
        savings = fixture("wayfinder/savings.json")
        savings["priced"] = False
        health = {"status": "ok", "offline": False}
        ctx = self.context(env={"WAYFINDER_GATEWAY_URL": base + "/"},
                           routes=routes(base, **{f"GET {base}/v1/savings": savings, f"GET {base}/healthz": health}))
        self.assertEqual(self.fetch(ctx)["detail"], "Gateway up · 1,400 requests/30d · saved 61.5%")

    def test_remote_http_is_refused(self):
        record = self.fetch(self.context(config={"baseUrl": "http://192.168.1.9:8088"}))
        self.assertEqual(record["state"], "error")
        self.assertEqual(self.transport.requests, [])

    def test_gateway_not_running(self):
        ctx = self.context(config={"enabled": True}, routes={f"GET {BASE}/healthz": OSError("refused")})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertIn("wayfinder-router serve", record["detail"])


if __name__ == "__main__":
    unittest.main()
