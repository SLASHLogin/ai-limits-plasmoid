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
import subprocess
import sys
import tempfile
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
        # And for a running Antigravity app's language server.
        self.helper.antigravity_servers = lambda: []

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

    # --- Antigravity -----------------------------------------------------

    def stub_antigravity(self, payload=None, status=200, error=None):
        h = self.helper
        server = {"httpsPort": 4443, "httpPort": 4080, "csrfToken": "csrf-test"}
        h.antigravity_servers = lambda: [server]
        seen = []

        def loopback_json(url, headers, data):
            seen.append({"url": url, "headers": headers, "body": json.loads(data)})
            return payload, status, error
        h.loopback_json = loopback_json
        return seen

    def test_antigravity_models_fold_into_one_window_per_vendor(self):
        h = self.helper
        seen = self.stub_antigravity(fixture("antigravity-user-status.json"))

        record = h.antigravity_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Google AI Pro")
        # The unmetered model and the empty GPT quota say nothing, so they
        # must not become windows of their own.
        self.assertEqual([w["label"] for w in record["windows"]], ["Gemini", "Claude"])

        # The request goes to the loopback server with the app's own token.
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["url"].startswith("https://127.0.0.1:4443/"))
        self.assertEqual(seen[0]["headers"]["X-Codeium-Csrf-Token"], "csrf-test")

    def test_antigravity_family_shows_its_tightest_model(self):
        """A model cap must not hide behind a looser one of the same vendor."""
        h = self.helper
        self.stub_antigravity(fixture("antigravity-user-status.json"))

        windows = self.windows_by_label(h.antigravity_source())
        claude = windows["Claude"]
        self.assertEqual(claude["unit"], "percent")
        self.assertAlmostEqual(claude["remaining"], 60.0)
        self.assertAlmostEqual(claude["usedPercentage"], 40.0)
        self.assertEqual(claude["resetAt"], "2026-12-15T00:28:58+00:00")

    def test_antigravity_quota_without_a_fraction_is_exhausted(self):
        """proto3 JSON drops a zero, so a reset with no fraction means 0 left."""
        h = self.helper
        self.stub_antigravity(fixture("antigravity-user-status.json"))

        gemini = self.windows_by_label(h.antigravity_source())["Gemini"]
        self.assertEqual(gemini["remaining"], 0)
        # Of the exhausted models, the one that frees up first sets the reset.
        self.assertEqual(gemini["resetAt"], "2026-12-15T18:00:00+00:00")

    def test_antigravity_closed_app_is_unauthenticated(self):
        h = self.helper
        h.antigravity_servers = lambda: []
        h.loopback_json = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request"))

        record = h.antigravity_source()
        self.assertEqual(record["state"], "unauthenticated")
        self.assertNotIn("windows", record)

    def test_antigravity_unreachable_server_is_an_error_not_a_number(self):
        h = self.helper
        self.stub_antigravity(error="Network request failed", status=0)

        record = h.antigravity_source()
        self.assertEqual(record["state"], "error")
        self.assertNotIn("windows", record)

    def test_antigravity_https_failure_falls_back_to_http(self):
        h = self.helper
        h.antigravity_servers = lambda: [{"httpsPort": 4443, "httpPort": 4080, "csrfToken": "t"}]
        urls = []

        def loopback_json(url, headers, data):
            urls.append(url)
            if url.startswith("https://"):
                return None, 0, "Network request failed"
            return fixture("antigravity-user-status.json"), 200, None
        h.loopback_json = loopback_json

        record = h.antigravity_source()
        self.assertEqual(record["state"], "ok")
        self.assertEqual([u.split(":")[0] for u in urls], ["https", "http"])

    def test_antigravity_daemon_files_of_exited_processes_are_skipped(self):
        # setUp stubs the discovery out; this test needs the real one.
        h = load_helper()
        h.process_cmdline = lambda pid: b"/opt/Antigravity/resources/bin/language_server\x00--app_data_dir\x00antigravity\x00"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "hub_1.json").write_text(json.dumps({
                "pid": os.getpid(), "httpsPort": 4443, "httpPort": 4080, "csrfToken": "live"}))
            (directory / "hub_2.json").write_text(json.dumps({
                "pid": 2 ** 22 + 1, "httpsPort": 5443, "httpPort": 5080, "csrfToken": "dead"}))
            (directory / "hub_3.json").write_text(json.dumps({
                "pid": os.getpid(), "httpsPort": "4443", "csrfToken": "no-port"}))
            h.antigravity_daemon_dir = lambda: directory

            servers = h.antigravity_servers()
        self.assertEqual([s["csrfToken"] for s in servers], ["live"])

    def test_antigravity_pid_of_another_user_is_not_the_app(self):
        """A pid this user may not signal was reused; the app runs as the user."""
        h = load_helper()
        # The helper shares this process's os module, so the patch must be
        # undone on the module itself rather than through the helper.
        denied = PermissionError(1, "Operation not permitted")
        with mock.patch.object(os, "kill", side_effect=denied):
            self.assertFalse(h.process_alive(1))

    def test_antigravity_non_positive_pids_never_signal(self):
        """pid <= 0 must return False without calling os.kill(0/-1, 0)."""
        h = load_helper()
        with mock.patch.object(os, "kill", side_effect=AssertionError("os.kill should not be called")):
            self.assertFalse(h.process_alive(0))
            self.assertFalse(h.process_alive(-1))
            self.assertFalse(h.process_alive(False))

    def test_antigravity_recycled_pid_of_same_user_is_skipped(self):
        """A stale daemon file whose pid now belongs to another user process is ignored."""
        h = load_helper()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "hub_1.json").write_text(json.dumps({
                "pid": os.getpid(), "httpsPort": 4443, "csrfToken": "reused"}))
            h.antigravity_daemon_dir = lambda: directory

            h.process_cmdline = lambda pid: b"/usr/bin/bash\x00-l\x00"
            self.assertEqual(h.antigravity_servers(), [])

            h.process_cmdline = lambda pid: b""
            self.assertEqual(h.antigravity_servers(), [])

            h.process_cmdline = lambda pid: None
            self.assertEqual([s["csrfToken"] for s in h.antigravity_servers()], ["reused"])

    def test_antigravity_malformed_daemon_records_are_skipped(self):
        """A corrupt daemon file must cost its own server, not the whole run."""
        h = load_helper()
        h.process_cmdline = lambda pid: b"/opt/Antigravity/resources/bin/language_server\x00"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "huge.json").write_text(json.dumps({
                "pid": 2 ** 40, "httpsPort": 4443, "csrfToken": "big"}))
            (directory / "unicode.json").write_text(json.dumps({
                "pid": os.getpid(), "httpsPort": 4443, "csrfToken": "snow\u2603"}))
            h.antigravity_daemon_dir = lambda: directory
            self.assertEqual(h.antigravity_servers(), [])

    def test_antigravity_loopback_request_refuses_redirects(self):
        h = self.helper
        handlers = []
        timeouts = []

        class Opener:
            def open(self, request, timeout):
                timeouts.append(timeout)
                raise h.HTTPException("not HTTP")

        def build_opener(*given):
            handlers.extend(given)
            return Opener()
        h.build_opener = build_opener

        payload, status, error = h.loopback_json("https://127.0.0.1:1/x", {}, b"{}")
        # A reply that is not HTTP fails this request instead of the run.
        self.assertEqual((payload, status, error), (None, 0, "Network request failed"))
        self.assertEqual(timeouts, [h.LOOPBACK_TIMEOUT_SECONDS])
        self.assertLess(h.LOOPBACK_TIMEOUT_SECONDS, h.COMMAND_TIMEOUT_SECONDS)
        refusing = [x for x in handlers if isinstance(x, h.NoRedirect)]
        self.assertEqual(len(refusing), 1)
        self.assertIsNone(refusing[0].redirect_request(None, None, 302, "Found", {}, "https://elsewhere"))

    def antigravity_payload(self, configs):
        return {"userStatus": {"cascadeModelConfigData": {"clientModelConfigs": configs}}}

    def test_antigravity_unreadable_reset_without_a_fraction_is_unknown(self):
        """Only a reset that parses makes an omitted fraction a zero."""
        h = self.helper
        self.stub_antigravity(self.antigravity_payload([
            {"modelId": "gemini-a", "quotaInfo": {"resetTime": "tomorrow"}},
            {"modelId": "claude-a", "quotaInfo": {"remainingFraction": 0.5, "resetTime": "2026-12-15T00:00:00Z"}},
        ]))
        record = h.antigravity_source()
        self.assertEqual([w["label"] for w in record["windows"]], ["Claude"])

    def test_antigravity_resets_compare_as_moments_not_strings(self):
        h = self.helper
        self.stub_antigravity(self.antigravity_payload([
            {"modelId": "gemini-a", "quotaInfo": {"resetTime": "2026-12-15T01:30:00Z"}},
            {"modelId": "gemini-b", "quotaInfo": {"resetTime": "2026-12-15T02:00:00+01:00"}},
        ]))
        gemini = self.windows_by_label(h.antigravity_source())["Gemini"]
        self.assertEqual(gemini["resetAt"], "2026-12-15T01:00:00+00:00")

    def test_antigravity_label_fallback_names_the_same_family(self):
        h = self.helper
        self.stub_antigravity(self.antigravity_payload([
            {"label": "GPT-OSS 120B (Medium)", "quotaInfo": {"remainingFraction": 0.25, "resetTime": "2026-12-15T00:00:00Z"}},
        ]))
        record = h.antigravity_source()
        self.assertEqual([w["label"] for w in record["windows"]], ["GPT"])

    def test_antigravity_reports_the_newest_server_s_failure(self):
        h = self.helper
        h.antigravity_servers = lambda: [
            {"httpsPort": 1, "httpPort": None, "csrfToken": "newest"},
            {"httpsPort": 2, "httpPort": None, "csrfToken": "oldest"},
        ]
        answers = {
            "newest": (None, 403, None),
            "oldest": (None, 0, "Network request failed"),
        }
        h.loopback_json = lambda url, headers, data: answers[headers["X-Codeium-Csrf-Token"]]

        record = h.antigravity_source()
        self.assertEqual(record["detail"], "Antigravity refused the quota request")

    def test_antigravity_non_object_answer_tries_the_next_server(self):
        """A reused port answering 200 with something else is not the app."""
        h = self.helper
        h.antigravity_servers = lambda: [
            {"httpsPort": 1, "httpPort": None, "csrfToken": "reused"},
            {"httpsPort": 2, "httpPort": None, "csrfToken": "live"},
        ]
        answers = {
            "reused": ([], 200, None),
            "live": (fixture("antigravity-user-status.json"), 200, None),
        }
        h.loopback_json = lambda url, headers, data: answers[headers["X-Codeium-Csrf-Token"]]

        self.assertEqual(h.antigravity_source()["state"], "ok")

    def test_antigravity_answer_without_a_user_tries_the_next_server(self):
        """A signed-out server, or any other JSON object, must not end the search."""
        h = self.helper
        h.antigravity_servers = lambda: [
            {"httpsPort": 1, "httpPort": None, "csrfToken": "signed-out"},
            {"httpsPort": 2, "httpPort": None, "csrfToken": "live"},
        ]
        answers = {
            "signed-out": ({}, 200, None),
            "live": (fixture("antigravity-user-status.json"), 200, None),
        }
        h.loopback_json = lambda url, headers, data: answers[headers["X-Codeium-Csrf-Token"]]

        self.assertEqual(h.antigravity_source()["state"], "ok")

    def test_antigravity_no_signed_in_server_is_unauthenticated(self):
        h = self.helper
        self.stub_antigravity({})

        self.assertEqual(h.antigravity_source()["state"], "unauthenticated")

    def test_antigravity_empty_user_status_tries_the_next_server(self):
        """A warming-up server with empty userStatus must not hide a ready one."""
        h = self.helper
        h.antigravity_servers = lambda: [
            {"httpsPort": 1, "httpPort": None, "csrfToken": "warming"},
            {"httpsPort": 2, "httpPort": None, "csrfToken": "live"},
        ]
        answers = {
            "warming": ({"userStatus": {}}, 200, None),
            "live": (fixture("antigravity-user-status.json"), 200, None),
        }
        h.loopback_json = lambda url, headers, data: answers[headers["X-Codeium-Csrf-Token"]]

        self.assertEqual(h.antigravity_source()["state"], "ok")

    def test_antigravity_only_empty_user_status_is_unknown(self):
        h = self.helper
        self.stub_antigravity({"userStatus": {}})

        record = h.antigravity_source()
        self.assertEqual(record["state"], "unknown")
        self.assertEqual(record["detail"], "Antigravity returned no model quota")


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
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        ids = [r["id"] for r in rows]
        self.assertNotIn("codexbar:codex", ids)
        self.assertIn("codexbar:cursor", ids)

    def test_window_minutes_become_this_widget_s_labels(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("5h", labels)
        self.assertIn("7d", labels)
        # 40% used must be reported as 60 remaining.
        self.assertAlmostEqual(labels["5h"]["remaining"], 60.0)

    def test_extra_rate_window_keeps_its_own_title(self):
        """A tighter per-feature cap must not hide behind a looser window."""
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        cursor = next(r for r in rows if r["id"] == "codexbar:cursor")
        labels = {w["label"]: w for w in cursor["windows"]}
        self.assertIn("Fast requests", labels)
        self.assertAlmostEqual(labels["Fast requests"]["remaining"], 15.0)

    def test_provider_with_no_windows_is_skipped(self):
        self.stub_cli(fixture("codexbar-usage.json"))
        rows = self.helper.codexbar_extra_providers({"codex", "claude", "copilot", "mistral", "antigravity"})
        self.assertNotIn("codexbar:gemini", [r["id"] for r in rows])

    def test_failing_cli_is_not_an_error_row(self):
        """An unusable CodexBar must degrade to silence, not a broken row."""
        self.stub_cli({}, returncode=1)
        self.assertEqual(self.helper.codexbar_extra_providers(set()), [])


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
