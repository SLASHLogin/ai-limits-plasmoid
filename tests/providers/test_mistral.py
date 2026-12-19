#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Mistral Vibe provider module."""

from __future__ import annotations

import json
import unittest

from testkit import ProviderTestCase, fixture


def subscription_page(payload) -> str:
    """Wrap one budget payload in the page's React Flight envelope."""
    body = json.dumps(payload, separators=(",", ":"))
    chunk = format(len(body.encode()), "x") + ":" + body + "\n"
    return '<script>self.__next_f.push([1,' + json.dumps(chunk) + '])</script>'


class MistralTest(ProviderTestCase):
    provider = "mistral"

    def test_spec(self):
        self.assertSpec()

    def test_without_a_cookie_is_unauthenticated(self):
        ctx = self.context()
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)
        self.assertIn("providers.json", record["detail"])
        self.assertEqual(self.transport.requests, [])

    def test_cookie_header_prefix_is_stripped_and_newline_rejected(self):
        page = fixture("mistral/subscription-page.html")
        ctx = self.context(
            config={"cookie": "Cookie: ory_session_default=abc123; csrftoken=tok"},
            routes={f"GET {self.module.SUBSCRIPTION_PAGE_URL}": page},
        )
        self.assertEqual(self.fetch(ctx)["state"], "ok")
        self.assertEqual(self.transport.header(0, "Cookie"), "ory_session_default=abc123; csrftoken=tok")

        bad = self.context(config={"cookie": "ory_session_x=abc\r\nX: y"})
        self.assertEqual(self.fetch(bad)["state"], "unauthenticated")
        self.assertEqual(self.transport.requests, [])

    def test_page_yields_both_allowance_windows(self):
        page = fixture("mistral/subscription-page.html")
        cookie = "ory_session_default=abc123; csrftoken=tok; theme=dark"
        ctx = self.context(
            config={"cookie": cookie},
            routes={f"GET {self.module.SUBSCRIPTION_PAGE_URL}": page},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["api", "vibe"])
        api, vibe = record["windows"]
        self.assertEqual(api["label"], "API")
        self.assertEqual(api["unit"], "count")
        self.assertAlmostEqual(api["limit"], 27.0)
        self.assertAlmostEqual(api["used"], 9.72)
        self.assertAlmostEqual(api["remaining"], 17.28)
        self.assertEqual(api["resetAt"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(api["period"], "month")
        self.assertEqual(vibe["label"], "Vibe Code")
        self.assertEqual(vibe["unit"], "count")
        self.assertAlmostEqual(vibe["limit"], 27.0)
        self.assertAlmostEqual(vibe["used"], 17.28)
        self.assertAlmostEqual(vibe["remaining"], 9.72)
        self.assertEqual(vibe["resetAt"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(vibe["period"], "month")
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.transport.header(0, "Cookie"), cookie)
        self.assertEqual(self.transport.header(0, "Referer"), self.module.SUBSCRIPTION_PAGE_URL)
        self.assertNoSecrets(record, "abc123", "tok")

    def test_page_without_a_vibe_budget_falls_back_to_the_console(self):
        page = subscription_page({"budget": {"api_budget": {
            "usage_percentage": 36.0, "initial_budget": 27.0,
            "currency": "EUR", "reset_at": "2026-11-01T00:00:00.000Z",
        }}})
        cookie = "theme=dark; ory_session_default=abc123; csrftoken=tok; other=1"
        ctx = self.context(
            config={"cookie": cookie},
            routes={
                f"GET {self.module.SUBSCRIPTION_PAGE_URL}": page,
                f"GET {self.module.VIBE_USAGE_URL}": fixture("mistral/vibe-usage.json"),
            },
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["api", "vibe"])
        api, vibe = record["windows"]
        self.assertEqual(api["unit"], "count")
        self.assertAlmostEqual(api["remaining"], 17.28)
        self.assertEqual(vibe["unit"], "percent")
        self.assertEqual(vibe["usedPercentage"], 64.0)
        self.assertEqual(vibe["resetAt"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(vibe["period"], "month")
        # Only the csrftoken and ory_session_* cookies cross to the console.
        self.assertEqual(self.transport.header(1, "X-CSRFToken"), "tok")
        self.assertEqual(self.transport.header(1, "Cookie"), "csrftoken=tok; ory_session_default=abc123")

    def test_page_without_an_api_budget_shows_only_the_vibe_window(self):
        page = subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 64.0, "initial_budget": 27.0,
            "currency": "EUR", "reset_at": "2026-11-01T00:00:00.000Z",
        }}})
        ctx = self.context(
            config={"cookie": "ory_session_default=abc123"},
            routes={f"GET {self.module.SUBSCRIPTION_PAGE_URL}": page},
        )
        record = self.normalized(ctx)
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["vibe"])
        self.assertEqual(len(self.transport.requests), 1)

    def test_plan_without_any_allowance_is_a_legitimate_absence(self):
        page = subscription_page({"budget": {"api_budget": {
            "usage_percentage": 0.0, "initial_budget": 0.0, "currency": "EUR",
        }}})
        ctx = self.context(
            config={"cookie": "ory_session_default=abc123; csrftoken=tok"},
            routes={
                f"GET {self.module.SUBSCRIPTION_PAGE_URL}": page,
                f"GET {self.module.VIBE_USAGE_URL}": (200, []),
            },
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)

    def test_without_a_session_cookie_is_a_note(self):
        ctx = self.context(config={"cookie": "csrftoken=tok"})
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "error")
        self.assertNotIn("windows", record)
        self.assertIn("ory_session", record["detail"])
        self.assertEqual(self.transport.requests, [])

    def test_session_expired_is_reported(self):
        ctx = self.context(
            config={"cookie": "ory_session_default=abc123"},
            routes={f"GET {self.module.SUBSCRIPTION_PAGE_URL}": (401, "")},
        )
        record = self.fetch(ctx)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("expired", record["detail"])

    def test_subscription_page_fixture_yields_both_budgets(self):
        page = fixture("mistral/subscription-page.html")
        budgets = self.module.parse_subscription_budgets(page)
        self.assertIsNotNone(budgets)
        self.assertAlmostEqual(budgets["api"]["usedPercentage"], 36.0)
        self.assertAlmostEqual(budgets["vibe"]["usedPercentage"], 64.0)
        self.assertAlmostEqual(budgets["vibe"]["used"], 17.28)
        self.assertAlmostEqual(budgets["vibe"]["remaining"], 9.72)

    def test_subscription_page_without_budgets_parses_to_none(self):
        page = '<script>self.__next_f.push([1,"1:{\\"a\\":1}\\n"])</script>'
        self.assertIsNone(self.module.parse_subscription_budgets(page))

    def test_subscription_page_with_two_distinct_budgets_is_ambiguous(self):
        first = subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 10.0, "initial_budget": 5.0, "currency": "EUR"}}})
        second = subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 20.0, "initial_budget": 5.0, "currency": "EUR"}}})
        self.assertIsNone(self.module.parse_subscription_budgets(first + second))

    def test_subscription_page_skips_byte_counted_text_rows(self):
        fake = json.dumps({"budget": {"vibe_budget": {
            "usage_percentage": 99.0, "initial_budget": 5.0, "currency": "EUR",
        }}}, separators=(",", ":"))
        payload = '{"note":"line one\n' + fake + '"}'
        body = "T" + format(len(payload.encode()), "x") + "," + payload
        chunk = format(len(body.encode()), "x") + ":" + body + "\n"
        page = '<script>self.__next_f.push([1,' + json.dumps(chunk) + '])</script>'
        self.assertIsNone(self.module.parse_subscription_budgets(page))

    def test_vibe_usage_rejects_out_of_range_percentage(self):
        ctx = self.context(routes={
            f"GET {self.module.VIBE_USAGE_URL}": [{"result": {"data": {"json": {"usage_percentage": 140.0}}}}],
        })
        self.assertIsNone(self.module.vibe_usage_fallback(ctx, {"csrftoken": "tok", "ory_session_x": "abc"}))

    def test_vibe_usage_rejects_unsafe_csrf_token(self):
        ctx = self.context()
        self.assertIsNone(self.module.vibe_usage_fallback(ctx, {"csrftoken": "bad;token", "ory_session_x": "abc"}))
        self.assertEqual(self.transport.requests, [])


if __name__ == "__main__":
    unittest.main()
