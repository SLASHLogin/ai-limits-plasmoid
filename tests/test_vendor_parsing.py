#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Parse recorded vendor responses without contacting any vendor.

test_helper.py covers the signed-out and configuration paths. This file covers
the part that only ran against a live account before: turning a real provider
payload into the windows the applet draws. The fixtures in tests/fixtures/ are
hand-written in the shape each endpoint returns, with invented numbers and no
credentials of any kind.
"""

import importlib.machinery
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HELPER = Path(os.environ.get(
    "LIMIT_WIDGET_HELPER", ROOT / "package/contents/tools/limit-widget-helper"))
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_helper():
    """Import the collector as a module so its functions can be called."""
    loader = importlib.machinery.SourceFileLoader("limit_widget_helper", str(HELPER))
    spec = importlib.util.spec_from_loader("limit_widget_helper", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class VendorParsingTest(unittest.TestCase):
    def setUp(self):
        self.helper = load_helper()
        # The Mistral row also reads a session cookie from the user's widget
        # configuration; tests must not depend on whatever providers.json
        # happens to sit on the machine running them.
        self.helper.mistral_cookie = lambda: None
        # Likewise for CLIProxyAPI's OAuth store: each test opts in explicitly.
        self.helper.codex_proxy_auth_paths = lambda: []
        self.helper.copilot_user = lambda: None

    def windows_by_label(self, record):
        return {w["label"]: w for w in record["windows"]}

    # --- Codex -----------------------------------------------------------

    def test_codex_payload_becomes_percent_windows(self):
        h = self.helper
        h.http_json = lambda *a, **k: (fixture("codex-usage.json"), {}, 200, None)
        h.codex_auth_path = lambda: self._codex_auth()

        record = h.codex_source()
        self.assertEqual(record["state"], "ok")
        windows = self.windows_by_label(record)

        # 42.5% used must be reported as remaining, not as used.
        self.assertAlmostEqual(windows["5h"]["remaining"], 57.5)
        self.assertAlmostEqual(windows["5h"]["used"], 42.5)
        self.assertEqual(windows["5h"]["unit"], "percent")
        self.assertAlmostEqual(windows["7d"]["remaining"], 88.0)

    def test_codex_model_specific_window_is_kept(self):
        """A model cap must not disappear behind the combined window."""
        h = self.helper
        h.http_json = lambda *a, **k: (fixture("codex-usage.json"), {}, 200, None)
        h.codex_auth_path = lambda: self._codex_auth()

        record = h.codex_source()
        windows = self.windows_by_label(record)
        # The Spark window is 80% used, tighter than either standard window,
        # and must carry its own label rather than colliding with "7d".
        self.assertIn("Spark 7d", windows)
        self.assertAlmostEqual(windows["Spark 7d"]["remaining"], 20.0)
        self.assertAlmostEqual(windows["7d"]["remaining"], 88.0)

    def test_codex_rate_limit_is_not_reported_as_zero(self):
        h = self.helper
        h.http_json = lambda *a, **k: (None, {}, 429, None)
        h.codex_auth_path = lambda: self._codex_auth()

        record = h.codex_source()
        self.assertEqual(record["state"], "rateLimited")
        self.assertNotIn("windows", record)

    def test_codex_flat_login_from_cliproxyapi_is_read(self):
        """CLIProxyAPI keeps the same token fields at the top level, not under "tokens"."""
        h = self.helper
        seen = {}

        def fake_request(url, headers, *a, **k):
            seen["auth"] = headers["Authorization"]
            seen["account"] = headers.get("ChatGPT-Account-Id")
            return fixture("codex-usage.json"), {}, 200, None

        h.http_json = fake_request
        h.codex_auth_path = lambda: self._codex_auth(flat=True)

        record = h.codex_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual(seen["auth"], "Bearer not-a-real-token")
        self.assertEqual(seen["account"], "acct")

    def test_refresh_keeps_hardlinked_login_in_sync(self):
        """A refreshed token must reach CLIProxyAPI's copy, not just a replaced file."""
        h = self.helper
        temp = Path(self.enterContext_tmp())
        cliproxy = temp / "cliproxy.json"
        cliproxy.write_text(json.dumps({
            "access_token": "old-token", "refresh_token": "refresh", "account_id": "acct"
        }), encoding="utf-8")
        link = temp / "auth.json"
        os.link(cliproxy, link)
        responses = [
            (None, {}, 401, None),
            ({"access_token": "new-token"}, {}, 200, None),
            (fixture("codex-usage.json"), {}, 200, None),
        ]
        h.http_json = lambda *a, **k: responses.pop(0)
        h.codex_auth_path = lambda: link

        self.assertEqual(h.codex_source()["state"], "ok")
        self.assertEqual(json.loads(cliproxy.read_text(encoding="utf-8"))["access_token"], "new-token")
        self.assertEqual(os.stat(link).st_ino, os.stat(cliproxy).st_ino)

    def test_stale_codex_login_falls_back_to_proxy_store(self):
        """A rotated refresh token in ~/.codex must not hide the proxy's live one."""
        h = self.helper
        temp = Path(self.enterContext_tmp())
        stale = temp / "auth.json"
        stale.write_text(json.dumps({
            "access_token": "stale-token",
            "refresh_token": "reused-token",
            "account_id": "acct",
        }), encoding="utf-8")
        proxy = temp / "codex-user-plus.json"
        proxy.write_text(json.dumps({
            "access_token": "live-token",
            "refresh_token": "live-refresh",
            "account_id": "acct",
            "type": "codex",
        }), encoding="utf-8")
        # Equal timestamps keep the CLI's file first, so the test exercises
        # the fallback rather than the newest-file shortcut.
        for path in (stale, proxy):
            os.utime(path, (1_700_000_000, 1_700_000_000))
        calls = []

        def fake_request(url, headers, *a, **k):
            calls.append((url, headers.get("Authorization")))
            if url == h.CODEX_REFRESH_URL:
                return {"error": {"code": "refresh_token_reused"}}, {}, 401, None
            if headers.get("Authorization") == "Bearer stale-token":
                return None, {}, 401, None
            return fixture("codex-usage.json"), {}, 200, None

        h.http_json = fake_request
        h.codex_auth_path = lambda: stale
        h.codex_proxy_auth_paths = lambda: [proxy]

        record = h.codex_source()
        self.assertEqual(record["state"], "ok")
        self.assertIn((h.CODEX_USAGE_URL, "Bearer live-token"), calls)

    def test_newest_codex_login_is_tried_before_the_stale_one(self):
        """The proxy's freshly rotated token must not be replayed after it is dead."""
        h = self.helper
        temp = Path(self.enterContext_tmp())
        stale = temp / "auth.json"
        stale.write_text(json.dumps({
            "access_token": "stale-token",
            "refresh_token": "reused-token",
            "account_id": "acct",
        }), encoding="utf-8")
        proxy = temp / "codex-user-plus.json"
        proxy.write_text(json.dumps({
            "access_token": "live-token",
            "refresh_token": "live-refresh",
            "account_id": "acct",
            "type": "codex",
        }), encoding="utf-8")
        os.utime(stale, (1_700_000_000, 1_700_000_000))
        os.utime(proxy, (1_700_000_001, 1_700_000_001))
        calls = []

        def fake_request(url, headers, *a, **k):
            calls.append(headers.get("Authorization"))
            return fixture("codex-usage.json"), {}, 200, None

        h.http_json = fake_request
        h.codex_auth_path = lambda: stale
        h.codex_proxy_auth_paths = lambda: [proxy]

        self.assertEqual(h.codex_source()["state"], "ok")
        self.assertEqual(calls, ["Bearer live-token"])

    def test_refresh_writes_back_to_the_proxy_file_it_read(self):
        """Refreshing a proxy login must not write a stray ~/.codex/auth.json."""
        h = self.helper
        temp = Path(self.enterContext_tmp())
        proxy = temp / "codex-user-plus.json"
        proxy.write_text(json.dumps({
            "access_token": "old-token",
            "refresh_token": "refresh",
            "account_id": "acct",
            "type": "codex",
        }), encoding="utf-8")
        responses = [
            (None, {}, 401, None),
            ({"access_token": "new-token"}, {}, 200, None),
            (fixture("codex-usage.json"), {}, 200, None),
        ]
        h.http_json = lambda *a, **k: responses.pop(0)
        h.codex_auth_path = lambda: temp / "missing-auth.json"
        h.codex_proxy_auth_paths = lambda: [proxy]

        self.assertEqual(h.codex_source()["state"], "ok")
        self.assertEqual(json.loads(proxy.read_text(encoding="utf-8"))["access_token"], "new-token")

    def _codex_auth(self, flat=False):
        path = Path(self.enterContext_tmp()) / "auth.json"
        tokens = {"access_token": "not-a-real-token", "account_id": "acct"}
        path.write_text(json.dumps(tokens if flat else {"tokens": tokens}), encoding="utf-8")
        return path

    def enterContext_tmp(self):
        import tempfile
        temp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(temp, ignore_errors=True))
        return temp

    # --- Claude ----------------------------------------------------------

    def test_claude_payload_becomes_percent_windows(self):
        h = self.helper
        h.claude_access_token = lambda stale_token=None: ("not-a-real-token", "")
        h.claude_credentials_path = lambda: Path(self.enterContext_tmp()) / "missing.json"
        h.claude_usage_request = lambda token: (fixture("claude-usage.json"), 200, None)

        record = h.claude_source()
        self.assertEqual(record["state"], "ok")
        windows = self.windows_by_label(record)
        self.assertAlmostEqual(windows["5h"]["remaining"], 75.0)
        self.assertAlmostEqual(windows["7d"]["remaining"], 92.0)

    def test_claude_per_model_weekly_window_is_kept(self):
        h = self.helper
        h.claude_access_token = lambda stale_token=None: ("not-a-real-token", "")
        h.claude_credentials_path = lambda: Path(self.enterContext_tmp()) / "missing.json"
        h.claude_usage_request = lambda token: (fixture("claude-usage.json"), 200, None)

        windows = self.windows_by_label(h.claude_source())
        self.assertIn("Opus 7d", windows)
        self.assertAlmostEqual(windows["Opus 7d"]["remaining"], 37.0)

    def test_claude_expired_login_is_not_a_number(self):
        h = self.helper
        h.claude_access_token = lambda stale_token=None: ("not-a-real-token", "")
        h.claude_credentials_path = lambda: Path(self.enterContext_tmp()) / "missing.json"
        h.claude_usage_request = lambda token: (None, 401, None)

        record = h.claude_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)

    # --- Copilot ---------------------------------------------------------

    def test_copilot_payload_becomes_a_counted_window(self):
        h = self.helper
        h.shutil_which = lambda name: "/usr/bin/gh"
        h.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0] if a else [], 0, json.dumps(fixture("copilot-user.json")), "")

        record = h.copilot_source()
        self.assertEqual(record["state"], "ok")
        window = record["windows"][0]
        self.assertEqual(window["remaining"], 217)
        self.assertEqual(window["limit"], 300)
        self.assertEqual(window["unit"], "count")

    def test_copilot_unlimited_is_not_converted_to_a_total(self):
        h = self.helper
        payload = fixture("copilot-user.json")
        payload["quota_snapshots"]["premium_interactions"] = {"unlimited": True}
        h.shutil_which = lambda name: "/usr/bin/gh"
        h.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0] if a else [], 0, json.dumps(payload), "")

        record = h.copilot_source()
        self.assertEqual(record["state"], "ok")
        self.assertNotIn("windows", record)
        self.assertIn("unlimited", record["detail"])

    def test_copilot_overage_shows_as_exhausted_not_unknown(self):
        h = self.helper
        payload = fixture("copilot-user.json")
        payload["quota_snapshots"]["premium_interactions"]["remaining"] = -12
        h.shutil_which = lambda name: "/usr/bin/gh"
        h.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0] if a else [], 0, json.dumps(payload), "")

        record = h.copilot_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["windows"][0]["remaining"], 0)
        self.assertEqual(record["windows"][0]["limit"], 300)

    def test_copilot_pinned_user_is_queried_with_its_own_token(self):
        """A pinned account is read even while gh's active one has no Copilot."""
        h = self.helper
        h.copilot_user = lambda: "octocat"
        h.shutil_which = lambda name: "/usr/bin/gh"
        calls = []

        def run(command, **kwargs):
            calls.append((command, (kwargs.get("env") or {}).get("GH_TOKEN")))
            if command[1:3] == ["auth", "token"]:
                return subprocess.CompletedProcess(command, 0, "pinned-token\n", "")
            return subprocess.CompletedProcess(command, 0, json.dumps(fixture("copilot-user.json")), "")

        h.subprocess.run = run
        record = h.copilot_source()
        self.assertEqual(calls[0][0], ["gh", "auth", "token", "--user", "octocat"])
        self.assertEqual(calls[1], (["gh", "api", "copilot_internal/user"], "pinned-token"))
        self.assertEqual(record["windows"][0]["remaining"], 217)

    def test_copilot_pinned_user_not_logged_in_is_unauthenticated(self):
        h = self.helper
        h.copilot_user = lambda: "octocat"
        h.shutil_which = lambda name: "/usr/bin/gh"
        h.subprocess.run = lambda command, **k: subprocess.CompletedProcess(
            command, 1, "", "no oauth token found for octocat")

        record = h.copilot_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("octocat", record["detail"])

    def test_copilot_gh_that_cannot_start_is_not_called_a_timeout(self):
        h = self.helper
        h.shutil_which = lambda name: "/usr/bin/gh"
        missing = FileNotFoundError(2, "No such file or directory")
        with mock.patch.object(h.subprocess, "run", side_effect=missing):
            record = h.copilot_source()
        self.assertEqual(record, {"state": "error",
                                  "detail": "GitHub CLI could not be started: No such file or directory"})

    def test_copilot_timeout_names_the_gh_step_and_limit(self):
        h = self.helper
        h.copilot_user = lambda: "octocat"
        h.shutil_which = lambda name: "/usr/bin/gh"
        timeout = subprocess.TimeoutExpired(["gh"], h.COMMAND_TIMEOUT_SECONDS)
        with mock.patch.object(h.subprocess, "run", side_effect=timeout):
            record = h.copilot_source()
        self.assertEqual(record["detail"], f"gh auth token timed out after {h.COMMAND_TIMEOUT_SECONDS}s")

    def test_copilot_account_without_access_names_the_account(self):
        h = self.helper
        payload = fixture("copilot-user.json")
        payload.update({"quota_snapshots": None, "access_type_sku": "no_access", "login": "octocat"})
        h.shutil_which = lambda name: "/usr/bin/gh"
        h.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0] if a else [], 0, json.dumps(payload), "")

        record = h.copilot_source()
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)
        self.assertEqual(record["detail"], "GitHub account octocat has no Copilot access")

    # --- Mistral ---------------------------------------------------------

    def stub_mistral_web(self, cookie=None, page=None, page_status=200,
                         fallback=None, fallback_status=200):
        """Stub the browser-session Admin page and the console fallback route."""
        h = self.helper
        h.mistral_cookie = lambda: cookie
        seen = {"calls": []}

        def fake_json(url, headers, *a, **k):
            seen["calls"].append(("json", url, headers))
            if url.startswith(h.MISTRAL_VIBE_USAGE_URL):
                return fallback, {}, fallback_status, None
            raise AssertionError("unexpected request to " + url)

        def fake_text(url, headers, *a, **k):
            seen["calls"].append(("text", url, headers))
            if page_status == 200:
                return page, 200, None
            return None, page_status, None

        h.http_json = fake_json
        h.http_text = fake_text
        return seen

    def subscription_page(self, payload):
        """Wrap one budget payload in the page's React Flight envelope."""
        body = json.dumps(payload, separators=(",", ":"))
        chunk = format(len(body.encode()), "x") + ":" + body + "\n"
        return '<script>self.__next_f.push([1,' + json.dumps(chunk) + '])</script>'

    def test_mistral_without_a_cookie_is_unauthenticated(self):
        h = self.helper
        h.mistral_cookie = lambda: None
        h.http_text = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request without a cookie"))

        record = h.mistral_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)
        self.assertIn("providers.json", record["detail"])

    def test_mistral_page_yields_both_allowance_windows(self):
        h = self.helper
        page = (FIXTURES / "mistral-subscription-page.html").read_text(encoding="utf-8")
        cookie = "ory_session_default=abc123; csrftoken=tok; theme=dark"
        seen = self.stub_mistral_web(cookie=cookie, page=page)

        record = h.mistral_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["api", "vibe"])
        api, vibe = record["windows"]
        # The fixture page carries a 36% API budget and a 64% Vibe budget,
        # both over a 27 EUR allowance.
        self.assertEqual(api["label"], "API")
        self.assertEqual(api["unit"], "count")
        self.assertAlmostEqual(api["limit"], 27.0)
        self.assertAlmostEqual(api["used"], 9.72)
        self.assertAlmostEqual(api["remaining"], 17.28)
        self.assertEqual(api["resetAt"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(vibe["label"], "Vibe Code")
        self.assertEqual(vibe["unit"], "count")
        self.assertAlmostEqual(vibe["limit"], 27.0)
        self.assertAlmostEqual(vibe["used"], 17.28)
        self.assertAlmostEqual(vibe["remaining"], 9.72)
        self.assertEqual(vibe["resetAt"], "2026-11-01T00:00:00+00:00")
        # The page carried both budgets, so the console fallback is not needed.
        self.assertFalse(any(url.startswith(h.MISTRAL_VIBE_USAGE_URL)
                             for _, url, _ in seen["calls"]))
        # The configured cookie is sent to the Admin page verbatim.
        page_call = next(c for c in seen["calls"] if c[0] == "text")
        self.assertEqual(page_call[2]["Cookie"], cookie)
        self.assertEqual(page_call[2]["Referer"], h.MISTRAL_SUBSCRIPTION_PAGE_URL)

    def test_mistral_page_without_a_vibe_budget_falls_back_to_the_console(self):
        h = self.helper
        # A page whose budget record carries only the API allowance.
        page = self.subscription_page({"budget": {"api_budget": {
            "usage_percentage": 36.0, "initial_budget": 27.0,
            "currency": "EUR", "reset_at": "2026-11-01T00:00:00.000Z",
        }}})
        cookie = "theme=dark; ory_session_default=abc123; csrftoken=tok; other=1"
        seen = self.stub_mistral_web(cookie=cookie, page=page,
                                     fallback=fixture("mistral-vibe-usage.json"))

        record = h.mistral_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["api", "vibe"])
        api, vibe = record["windows"]
        self.assertEqual(api["unit"], "count")
        self.assertAlmostEqual(api["remaining"], 17.28)
        # The console route answers a percentage only.
        self.assertEqual(vibe["unit"], "percent")
        self.assertEqual(vibe["usedPercentage"], 64.0)
        self.assertEqual(vibe["resetAt"], "2026-11-01T00:00:00+00:00")
        # Only the csrftoken and ory_session_* cookies cross to the console.
        fallback_call = next(c for c in seen["calls"]
                             if c[1].startswith(h.MISTRAL_VIBE_USAGE_URL))
        headers = fallback_call[2]
        self.assertEqual(headers["X-CSRFToken"], "tok")
        self.assertEqual(headers["Cookie"], "csrftoken=tok; ory_session_default=abc123")

    def test_mistral_page_without_an_api_budget_shows_only_the_vibe_window(self):
        h = self.helper
        page = self.subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 64.0, "initial_budget": 27.0,
            "currency": "EUR", "reset_at": "2026-11-01T00:00:00.000Z",
        }}})
        seen = self.stub_mistral_web(cookie="ory_session_default=abc123", page=page)

        record = h.mistral_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["id"] for w in record["windows"]], ["vibe"])
        self.assertFalse(any(url.startswith(h.MISTRAL_VIBE_USAGE_URL)
                             for _, url, _ in seen["calls"]))

    def test_mistral_plan_without_any_allowance_is_a_legitimate_absence(self):
        h = self.helper
        page = self.subscription_page({"budget": {"api_budget": {
            "usage_percentage": 0.0, "initial_budget": 0.0, "currency": "EUR",
        }}})
        self.stub_mistral_web(cookie="ory_session_default=abc123; csrftoken=tok", page=page)

        record = h.mistral_source()
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)

    def test_mistral_without_a_session_cookie_is_a_note(self):
        h = self.helper
        seen = self.stub_mistral_web(cookie="csrftoken=tok")

        record = h.mistral_source()
        self.assertEqual(record["state"], "error")
        self.assertNotIn("windows", record)
        self.assertIn("ory_session", record["detail"])
        # No request is made without a session cookie.
        self.assertEqual(seen["calls"], [])

    def test_mistral_session_expired_is_reported(self):
        h = self.helper
        self.stub_mistral_web(cookie="ory_session_default=abc123", page_status=401)

        record = h.mistral_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertIn("expired", record["detail"])

    def test_subscription_page_fixture_yields_both_budgets(self):
        h = self.helper
        page = (FIXTURES / "mistral-subscription-page.html").read_text(encoding="utf-8")
        budgets = h.parse_subscription_budgets(page)
        self.assertIsNotNone(budgets)
        self.assertAlmostEqual(budgets["api"]["usedPercentage"], 36.0)
        self.assertAlmostEqual(budgets["vibe"]["usedPercentage"], 64.0)
        self.assertAlmostEqual(budgets["vibe"]["used"], 17.28)
        self.assertAlmostEqual(budgets["vibe"]["remaining"], 9.72)

    def test_subscription_page_without_budgets_parses_to_none(self):
        h = self.helper
        page = '<script>self.__next_f.push([1,"1:{\\"a\\":1}\\n"])</script>'
        self.assertIsNone(h.parse_subscription_budgets(page))

    def test_subscription_page_with_two_distinct_budgets_is_ambiguous(self):
        """A contradictory page reads as no data, not a wrong number."""
        h = self.helper
        first = self.subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 10.0, "initial_budget": 5.0, "currency": "EUR"}}})
        second = self.subscription_page({"budget": {"vibe_budget": {
            "usage_percentage": 20.0, "initial_budget": 5.0, "currency": "EUR"}}})
        self.assertIsNone(h.parse_subscription_budgets(first + second))

    def test_subscription_page_skips_byte_counted_text_rows(self):
        """A budget embedded in a text row's payload must not be parsed."""
        h = self.helper
        fake = json.dumps({"budget": {"vibe_budget": {
            "usage_percentage": 99.0, "initial_budget": 5.0, "currency": "EUR",
        }}}, separators=(",", ":"))
        payload = '{"note":"line one\n' + fake + '"}'
        body = "T" + format(len(payload.encode()), "x") + "," + payload
        chunk = format(len(body.encode()), "x") + ":" + body + "\n"
        page = '<script>self.__next_f.push([1,' + json.dumps(chunk) + '])</script>'
        self.assertIsNone(h.parse_subscription_budgets(page))

    def test_mistral_vibe_usage_rejects_out_of_range_percentage(self):
        h = self.helper
        payload = [{"result": {"data": {"json": {"usage_percentage": 140.0}}}}]
        h.http_json = lambda *a, **k: (payload, {}, 200, None)
        pairs = {"csrftoken": "tok", "ory_session_x": "abc"}
        self.assertIsNone(h.mistral_vibe_usage_fallback(pairs))

    def test_mistral_vibe_usage_rejects_unsafe_csrf_token(self):
        h = self.helper
        h.http_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request"))
        pairs = {"csrftoken": "bad;token", "ory_session_x": "abc"}
        self.assertIsNone(h.mistral_vibe_usage_fallback(pairs))


class SnapshotPrecedenceTest(unittest.TestCase):
    """A saved limits.json snapshot is the credential-free fallback.

    A live sign-in always wins over it; the snapshot is read only when no
    live credential exists, never to shadow one with frozen values.
    """

    def setUp(self):
        self.helper = load_helper()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config_home = Path(self.temp.name) / "config"
        (self.config_home / "limit-widget").mkdir(parents=True)
        self.saved_environ = os.environ.copy()

        def restore():
            os.environ.clear()
            os.environ.update(self.saved_environ)

        self.addCleanup(restore)
        os.environ["XDG_CONFIG_HOME"] = str(self.config_home)
        # Keep the optional CodexBar CLI out of the snapshot.
        os.environ["LIMIT_WIDGET_CODEXBAR"] = str(Path(self.temp.name) / "no-codexbar")

    def write_limits(self, payload):
        (self.config_home / "limit-widget" / "limits.json").write_text(
            json.dumps(payload), encoding="utf-8")

    def stub_auto(self, state):
        def auto_source(provider_id):
            if provider_id == "mistral":
                if state == "live":
                    return {"state": "ok", "windows": [{
                        "id": "api", "label": "API Usage", "unit": "count",
                        "remaining": 25.5, "limit": 25.5, "used": 0.0,
                    }]}
                return {"state": state, "detail": "stubbed"}
            return {"state": "unsupported"}
        self.helper.auto_source = auto_source

    def mistral_provider(self):
        snapshot = self.helper.snapshot()
        return next(p for p in snapshot["providers"] if p["id"] == "mistral")

    def test_live_source_wins_over_a_saved_snapshot(self):
        self.write_limits({"providers": {"mistral": {"remaining": 1, "limit": 2}}})
        self.stub_auto("live")

        provider = self.mistral_provider()
        self.assertEqual(provider["state"], "ok")
        self.assertEqual(provider["remaining"], 25.5)
        self.assertEqual(provider["limit"], 25.5)

    def test_saved_snapshot_is_used_when_no_live_sign_in_exists(self):
        self.write_limits({"providers": {"mistral": {"remaining": 17.25, "limit": 27}}})
        self.stub_auto("unauthenticated")

        provider = self.mistral_provider()
        self.assertEqual(provider["remaining"], 17.25)
        self.assertEqual(provider["limit"], 27)

    def test_live_error_does_not_fall_back_to_a_stale_snapshot(self):
        self.write_limits({"providers": {"mistral": {"remaining": 17.25, "limit": 27}}})
        self.stub_auto("error")

        provider = self.mistral_provider()
        self.assertEqual(provider["state"], "error")
        self.assertIsNone(provider["remaining"])


class MistralCookieTest(unittest.TestCase):
    """The session cookie is read from the widget's own providers.json."""

    def setUp(self):
        self.helper = load_helper()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config_home = Path(self.temp.name) / "config"
        (self.config_home / "limit-widget").mkdir(parents=True)
        self.saved = os.environ.copy()

        def restore():
            os.environ.clear()
            os.environ.update(self.saved)

        self.addCleanup(restore)
        os.environ["XDG_CONFIG_HOME"] = str(self.config_home)

    def write_providers(self, payload):
        (self.config_home / "limit-widget" / "providers.json").write_text(
            json.dumps(payload), encoding="utf-8")

    def test_cookie_is_read_from_providers_json(self):
        self.write_providers({"providers": {"mistral": {"cookie": "ory_session_x=abc; csrftoken=t"}}})
        self.assertEqual(self.helper.mistral_cookie(), "ory_session_x=abc; csrftoken=t")

    def test_cookie_header_prefix_is_stripped(self):
        self.write_providers({"providers": {"mistral": {"cookie": "Cookie: ory_session_x=abc"}}})
        self.assertEqual(self.helper.mistral_cookie(), "ory_session_x=abc")

    def test_other_providers_are_ignored(self):
        self.write_providers({"providers": {"codex": {"cookie": "nope"}}})
        self.assertIsNone(self.helper.mistral_cookie())

    def test_missing_file_is_none(self):
        self.assertIsNone(self.helper.mistral_cookie())

    def test_cookie_with_a_newline_is_rejected(self):
        self.write_providers({"providers": {"mistral": {"cookie": "ory_session_x=abc\r\nX: y"}}})
        self.assertIsNone(self.helper.mistral_cookie())


class CodexBarInteropTest(unittest.TestCase):
    """CodexBar is optional: absent it changes nothing, present it adds rows."""

    def setUp(self):
        self.helper = load_helper()

    def stub_cli(self, payload, returncode=0):
        h = self.helper
        h.shutil_which = lambda name: "/usr/bin/codexbar" if name == "codexbar" else None
        h.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(
            a[0] if a else [], returncode, json.dumps(payload), "")

    def test_absent_cli_adds_nothing(self):
        h = self.helper
        h.shutil_which = lambda name: None
        self.assertEqual(h.codexbar_extra_providers(set()), [])

    def test_only_providers_without_a_native_collector_are_added(self):
        """The native collectors need no binary, so they must keep their own rows."""
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral"})
        ids = [r["id"] for r in rows]
        self.assertNotIn("codexbar:codex", ids)
        self.assertIn("codexbar:cursor", ids)

    def test_window_minutes_become_this_widget_s_labels(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("5h", labels)
        self.assertIn("7d", labels)
        # 40% used must be reported as 60 remaining.
        self.assertAlmostEqual(labels["5h"]["remaining"], 60.0)

    def test_extra_rate_window_keeps_its_own_title(self):
        """A tighter per-feature cap must not hide behind a looser window."""
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("Fast requests", labels)
        self.assertAlmostEqual(labels["Fast requests"]["remaining"], 15.0)

    def test_provider_with_no_windows_is_skipped(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral"})
        self.assertNotIn("codexbar:gemini", [r["id"] for r in rows])

    def test_failing_cli_is_not_an_error_row(self):
        """An unusable CodexBar must degrade to silence, not a broken row."""
        self.stub_cli({}, returncode=1)
        self.assertEqual(self.helper.codexbar_extra_providers(set()), [])


class AntigravityTest(unittest.TestCase):
    """Antigravity's quota comes from agy's own usage report, run as a process.

    A stand-in agy prints a canned report, records how it was run, and can try
    to open a browser the way a sign-in does, so the whole run is exercised
    without the real CLI or any account.
    """

    def setUp(self):
        self.helper = load_helper()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def fake_agy(self, stdout, returncode=0, body=":"):
        report = self.root / "report.txt"
        report.write_text(stdout, encoding="utf-8")
        record = self.root / "calls.txt"
        program = self.root / "agy"
        program.write_text("\n".join([
            "#!/bin/sh",
            f"printf '%s\\n' \"$@\" > {shlex.quote(str(record))}",
            f"printf 'auto_update=%s browser=%s\\n' \"$AGY_CLI_DISABLE_AUTO_UPDATE\" \"$BROWSER\" >> {shlex.quote(str(record))}",
            body,
            f"cat {shlex.quote(str(report))}",
            f"exit {returncode}",
            "",
        ]), encoding="utf-8")
        program.chmod(0o755)
        return str(program), record

    def test_quota_buckets_become_percent_windows(self):
        windows = {w["label"]: w for w in self.helper.antigravity_windows(fixture("antigravity-usage.json"))}
        # A 0.75 remaining fraction is 75% left, 25% used, with the bucket's reset.
        self.assertAlmostEqual(windows["Gemini 7d"]["remaining"], 75.0)
        self.assertAlmostEqual(windows["Gemini 7d"]["used"], 25.0)
        self.assertEqual(windows["Gemini 7d"]["unit"], "percent")
        self.assertEqual(windows["Gemini 7d"]["resetAt"], "2026-11-29T16:28:57Z")
        self.assertAlmostEqual(windows["Claude/GPT 7d"]["remaining"], 40.0)

    def test_disabled_five_hour_bucket_is_not_reported(self):
        """The CLI prints a bucket with no reset and nothing left as "disabled":
        the 5h window does not apply, so it must not show as an exhausted one."""
        labels = [w["label"] for w in self.helper.antigravity_windows(fixture("antigravity-usage.json"))]
        self.assertEqual(labels, ["Gemini 7d", "Claude/GPT 7d"])

    def test_disabled_bucket_with_blank_reset_time_is_skipped(self):
        report = fixture("antigravity-usage.json")
        five_hour = report["command"]["data"]["groups"][1]["buckets"][1]
        five_hour["remaining_fraction"] = 0
        five_hour["reset_time"] = "   "
        labels = [w["label"] for w in self.helper.antigravity_windows(report)]
        self.assertEqual(labels, ["Gemini 7d", "Claude/GPT 7d"])

    def test_bucket_flagged_disabled_is_skipped_even_when_full(self):
        """agy 1.5.14 marks the inapplicable 5h bucket "disabled": true with a
        remaining_fraction of 1 and no reset; it must not appear as 100% left."""
        report = fixture("antigravity-usage.json")
        five_hour = report["command"]["data"]["groups"][1]["buckets"][1]
        five_hour.pop("reset_time", None)
        five_hour["disabled"] = True
        five_hour["remaining_fraction"] = 1
        labels = [w["label"] for w in self.helper.antigravity_windows(report)]
        self.assertEqual(labels, ["Gemini 7d", "Claude/GPT 7d"])

    def test_group_name_casing_variations_are_mapped(self):
        report = fixture("antigravity-usage.json")
        report["command"]["data"]["groups"][1]["name"] = "Claude and GPT Models"
        labels = [w["label"] for w in self.helper.antigravity_windows(report)]
        self.assertEqual(labels, ["Gemini 7d", "Claude/GPT 7d"])

    def test_active_five_hour_window_leads_the_weekly_ones(self):
        """The panel reads the first window as the session value, so 5h leads."""
        report = fixture("antigravity-usage.json")
        five_hour = report["command"]["data"]["groups"][1]["buckets"][1]
        five_hour["remaining_fraction"] = 0.6
        five_hour["reset_time"] = "2026-11-22T16:00:00Z"
        labels = [w["label"] for w in self.helper.antigravity_windows(report)]
        self.assertEqual(labels, ["Claude/GPT 5h", "Gemini 7d", "Claude/GPT 7d"])

    def test_malformed_bucket_is_skipped_rather_than_zeroed(self):
        report = fixture("antigravity-usage.json")
        report["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = "0.5"
        labels = [w["label"] for w in self.helper.antigravity_windows(report)]
        self.assertEqual(labels, ["Claude/GPT 7d"])

    def test_report_runs_as_print_mode_usage_without_updates_or_a_browser(self):
        program, record = self.fake_agy(json.dumps(fixture("antigravity-usage.json")))
        report, error = self.helper.antigravity_report(program)
        self.assertIsNone(error)
        self.assertEqual(report["status"], "SUCCESS")
        self.assertEqual(record.read_text(encoding="utf-8").splitlines(), [
            "-p", "/usage", "--output-format", "json",
            "auto_update=true browser=/bin/false",
        ])

    def test_sign_in_that_asks_for_a_browser_opens_none(self):
        """A signed-out refresh must not pop a browser window every time it runs."""
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        opened = self.root / "opened.txt"
        system_opener = bin_dir / "xdg-open"
        system_opener.write_text(f"#!/bin/sh\necho opened > {shlex.quote(str(opened))}\n", encoding="utf-8")
        system_opener.chmod(0o755)
        program, _ = self.fake_agy(
            json.dumps(fixture("antigravity-usage.json")),
            body="xdg-open https://accounts.example.invalid/signin",
        )
        with mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}):
            report, _ = self.helper.antigravity_report(program)
        self.assertIsNotNone(report)
        self.assertFalse(opened.exists())

    def test_failed_report_is_an_error_not_a_zero(self):
        program, _ = self.fake_agy(json.dumps(fixture("antigravity-usage.json")), returncode=1)
        self.assertEqual(self.helper.antigravity_report(program),
                         (None, "Antigravity usage report failed"))

    def test_report_that_did_not_succeed_is_an_error(self):
        program, _ = self.fake_agy(json.dumps({"status": "FAILURE"}))
        self.assertEqual(self.helper.antigravity_report(program),
                         (None, "Antigravity usage report failed"))

    def test_unparseable_report_is_an_error(self):
        program, _ = self.fake_agy("not json")
        self.assertEqual(self.helper.antigravity_report(program),
                         (None, "Antigravity returned invalid usage JSON"))

    def test_hung_report_is_abandoned_and_its_children_are_killed(self):
        """A language server left running would pile up one per refresh."""
        self.helper.ANTIGRAVITY_TIMEOUT_SECONDS = 1
        program, _ = self.fake_agy("", body="sleep 30")
        started = time.monotonic()
        report, error = self.helper.antigravity_report(program)
        self.assertIsNone(report)
        self.assertEqual(error, "Antigravity usage report timed out after 1s")
        self.assertLess(time.monotonic() - started, 10)

    def test_kill_session_ignores_permission_error_from_recycled_pid(self):
        fake_process = mock.Mock()
        fake_process.pid = 99999
        with mock.patch("os.killpg", side_effect=PermissionError("Operation not permitted")):
            # Must not raise PermissionError
            self.helper._kill_session(fake_process)

    def test_source_reports_the_buckets_agy_returns(self):
        program, _ = self.fake_agy(json.dumps(fixture("antigravity-usage.json")))
        self.helper.antigravity_program = lambda: program
        record = self.helper.antigravity_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Gemini 7d", "Claude/GPT 7d"])
        self.assertAlmostEqual(record["windows"][0]["remaining"], 75.0)

    def test_report_without_quota_buckets_is_unknown_not_zero(self):
        empty = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": []}}}
        program, _ = self.fake_agy(json.dumps(empty))
        self.helper.antigravity_program = lambda: program
        record = self.helper.antigravity_source()
        self.assertEqual(record["state"], "unknown")
        self.assertNotIn("windows", record)

    def test_missing_agy_is_unauthenticated(self):
        self.helper.antigravity_program = lambda: None
        self.assertEqual(self.helper.antigravity_source()["state"], "unauthenticated")

    def test_single_weekly_bucket_is_one_window(self):
        """agy 1.5.21 reports only a weekly Gemini bucket, which is then the one window."""
        windows = self.helper.antigravity_windows(fixture("antigravity-usage-single-bucket.json"))
        self.assertEqual([w["label"] for w in windows], ["Gemini 7d"])
        self.assertAlmostEqual(windows[0]["remaining"], 100.0)
        self.assertEqual(windows[0]["resetAt"], "2026-12-09T04:19:04Z")

    def test_spent_single_bucket_stays_visible_at_zero(self):
        """A spent weekly cap still carries its reset, so it shows at 0%, not dropped."""
        report = fixture("antigravity-usage-single-bucket.json")
        report["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = 0
        windows = self.helper.antigravity_windows(report)
        self.assertEqual([w["label"] for w in windows], ["Gemini 7d"])
        self.assertAlmostEqual(windows[0]["remaining"], 0.0)
        self.assertAlmostEqual(windows[0]["used"], 100.0)

    def test_source_reports_the_single_gemini_window(self):
        program, _ = self.fake_agy(json.dumps(fixture("antigravity-usage-single-bucket.json")))
        self.helper.antigravity_program = lambda: program
        record = self.helper.antigravity_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([w["label"] for w in record["windows"]], ["Gemini 7d"])

    def test_fractional_remaining_avoids_binary_float_noise(self):
        report = fixture("antigravity-usage-single-bucket.json")
        report["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = 0.7
        windows = self.helper.antigravity_windows(report)
        self.assertEqual(windows[0]["remaining"], 70.0)
        self.assertEqual(windows[0]["used"], 30.0)

    def test_signed_out_agy_aborts_auth_wait_and_reports_unauthenticated(self):
        """Signed-out agy waits 60s for OAuth callback; abort as soon as it prompts."""
        program, _ = self.fake_agy(
            "",
            body=(
                "echo 'Authentication required. Please visit the URL to log in:' >&2\n"
                "echo 'Waiting for authentication (timeout 60s)...' >&2\n"
                "sleep 30"
            ),
        )
        self.helper.antigravity_program = lambda: program
        started = time.monotonic()
        record = self.helper.antigravity_source()
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(record["detail"], self.helper.ANTIGRAVITY_AUTH_DETAIL)

    def test_api_key_agy_reports_unauthenticated(self):
        """GEMINI_API_KEY sessions exit 2 without account quota; treat as unauthenticated."""
        program, _ = self.fake_agy(
            "",
            returncode=2,
            body="echo '/usage is not available with a GEMINI_API_KEY' >&2",
        )
        self.helper.antigravity_program = lambda: program
        record = self.helper.antigravity_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertEqual(record["detail"], self.helper.ANTIGRAVITY_API_KEY_DETAIL)

    def test_agy_runs_in_isolated_temp_cwd(self):
        cwd_file = self.root / "cwd.txt"
        program, _ = self.fake_agy(
            json.dumps(fixture("antigravity-usage-single-bucket.json")),
            body=f"pwd > {shlex.quote(str(cwd_file))}",
        )
        report, error = self.helper.antigravity_report(program)
        self.assertIsNone(error)
        self.assertIsNotNone(report)
        recorded_cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
        self.assertNotEqual(recorded_cwd, Path.cwd())
        self.assertTrue(recorded_cwd.name.startswith("limit-widget-agy-"))


class NoNetworkTest(unittest.TestCase):
    """The guard is only worth having if it actually refuses a connection."""

    def test_outbound_connections_are_blocked(self):
        import socket
        if not hasattr(socket, "create_connection"):
            self.skipTest("no socket module")
        try:
            import sitecustomize
        except ImportError:
            self.skipTest("guard not on PYTHONPATH; run via tests/run-offline.sh")
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 443), timeout=2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
