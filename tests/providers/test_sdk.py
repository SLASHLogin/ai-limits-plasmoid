#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""The provider toolkit, and how the helper loads and runs provider modules."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from testkit import ROOT, ProviderTestCase, _helper, sdk

HELPER = ROOT / "package/contents/tools/limit-widget-helper"


class ValuesTest(unittest.TestCase):
    def test_num(self):
        self.assertEqual(sdk.num("12.5"), 12.5)
        self.assertEqual(sdk.num("1,024"), 1024)
        self.assertIsNone(sdk.num(True))
        self.assertIsNone(sdk.num(float("nan")))
        self.assertIsNone(sdk.num(-1))
        self.assertEqual(sdk.num(-1, allow_negative=True), -1)

    def test_iso(self):
        self.assertEqual(sdk.iso("2026-12-01T00:00:00Z"), "2026-12-01T00:00:00+00:00")
        self.assertEqual(sdk.iso(1764547200), "2025-12-01T00:00:00+00:00")
        self.assertEqual(sdk.iso(1764547200000), "2025-12-01T00:00:00+00:00")
        self.assertIsNone(sdk.iso("soon"))

    def test_dig(self):
        self.assertEqual(sdk.dig({"a": [{"b": 2}]}, "a", 0, "b"), 2)
        self.assertIsNone(sdk.dig({"a": []}, "a", 0, "b"))

    def test_period_label(self):
        self.assertEqual(sdk.period_label(300), "5h")
        self.assertEqual(sdk.period_label(10080), "7d")
        self.assertEqual(sdk.period_label(120), "2h")
        self.assertEqual(sdk.period_label(None, "Session"), "Session")


class MoneyTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(sdk.money(1234.5), "$1,234.50")
        self.assertEqual(sdk.money(-5), "-$5.00")
        self.assertEqual(sdk.money(3, "eur"), "€3.00")
        self.assertEqual(sdk.money(-12, "CHF"), "-12.00 CHF")


class RecordsTest(unittest.TestCase):
    def test_percent_window(self):
        item = sdk.window("five_hour", "5h", remaining_percent=40, reset_at=1764547200)
        self.assertEqual(item["used_percentage"], 60.0)
        self.assertEqual(item["resetAt"], "2025-12-01T00:00:00+00:00")

    def test_window_length_and_datetime_reset(self):
        from datetime import datetime, timezone
        item = sdk.window("d", "Day", used=1, limit=4, minutes=1440,
                          reset_at=datetime(2026, 12, 2, tzinfo=timezone.utc))
        self.assertEqual(item["windowMinutes"], 1440)
        self.assertEqual(item["resetAt"], "2026-12-02T00:00:00+00:00")
        self.assertEqual(_helper().normalize_window(item, "d", "Day")["windowMinutes"], 1440)

    def test_counted_window_needs_a_limit(self):
        self.assertIsNone(sdk.window("x", "X", used=3))
        self.assertIsNone(sdk.window("x", "X", used=3, limit=0))
        item = sdk.window("x", "X", used=3, limit=10, currency="usd")
        self.assertEqual((item["remaining"], item["currency"]), (7, "USD"))

    def test_ok_without_values_is_unknown(self):
        self.assertEqual(sdk.ok([None])["state"], "unknown")

    def test_ok_with_only_a_detail_stays_ok(self):
        record = sdk.ok([None], detail="$12.30 this month")
        self.assertEqual(record["state"], "ok")
        spec = {"id": "x", "name": "X", "shortName": "X", "symbol": "s.svg", "url": "", "defaultDetail": ""}
        normalized = _helper().normalize(record, spec)
        self.assertEqual((normalized["state"], normalized["detail"]), ("ok", "$12.30 this month"))

    def test_failure_by_status(self):
        self.assertEqual(sdk.failure(sdk.Response(401))["state"], "unauthenticated")
        self.assertEqual(sdk.failure(sdk.Response(403))["state"], "forbidden")
        self.assertEqual(sdk.failure(sdk.Response(429))["state"], "rateLimited")
        self.assertEqual(sdk.failure(sdk.Response(500))["state"], "error")
        self.assertEqual(sdk.failure(sdk.Response(0, error="network request failed"))["state"], "error")

    def test_helper_keeps_balances_and_currency(self):
        helper = _helper()
        spec = {"id": "x", "name": "X", "shortName": "X", "symbol": "s.svg", "url": "", "defaultDetail": ""}
        record = helper.normalize(sdk.ok(
            [sdk.window("m", "Month", used=2.5, limit=10, currency="USD")],
            balances=[sdk.balance("credits", "Credits", -1.5, "USD"), {"amount": "no"}],
        ), spec)
        self.assertEqual(record["windows"][0]["currency"], "USD")
        self.assertEqual(record["balances"], [{"id": "credits", "label": "Credits", "amount": -1.5, "currency": "USD"}])
        only_balance = helper.normalize(sdk.ok(balances=[sdk.balance("b", "Balance", 3)]), spec)
        self.assertEqual(only_balance["state"], "ok")


class FiniteValuesTest(unittest.TestCase):
    def test_nan_and_infinity_are_not_numbers(self):
        helper = _helper()
        for value in (float("nan"), float("inf"), float("-inf")):
            self.assertIsNone(helper.finite_number(value))
        spec = {"id": "x", "name": "X", "shortName": "X", "symbol": "s.svg", "url": "", "defaultDetail": ""}
        record = helper.normalize({"windows": [{"remaining": float("nan"), "limit": 10},
                                               {"used_percentage": float("inf")}]}, spec)
        self.assertEqual(record["windows"], [])
        json.dumps(record, allow_nan=False)


class EndpointPolicyTest(ProviderTestCase):
    """Where a configured endpoint may send a credential."""

    def test_shapes(self):
        url = sdk.endpoint_url
        self.assertEqual(url("HTTPS://Gw.example.com/v1/"), "https://Gw.example.com/v1")
        self.assertEqual(url("gw.example.com", bare_host=True), "https://gw.example.com")
        self.assertIsNone(url("gw.example.com"))
        self.assertEqual(url("https://gw.example.com/?a=1", query=True), "https://gw.example.com/?a=1")
        self.assertIsNone(url("https://gw.example.com/x", path=False))
        self.assertEqual(url("https://gw.example.com/", path=False), "https://gw.example.com")

    def test_refusals(self):
        url = sdk.endpoint_url
        for raw in ("https://gw.example.com:abc", "https://[::1", "https://gw.example.com/a b", "https://u@gw.example.com",
                    "https://gw%2eexample.com", "https://gw.example.com#x", "https://gw.example.com?", "ftp://gw.example.com",
                    "http://gw.example.com", "http:gw.local", 42, None, "  "):
            self.assertIsNone(url(raw, bare_host=True), raw)

    def test_plain_http_policy(self):
        url = sdk.endpoint_url
        self.assertEqual(url("http://localhost:4000", http="loopback"), "http://localhost:4000")
        self.assertEqual(url("http://api.localhost", http="loopback"), "http://api.localhost")
        self.assertIsNone(url("http://10.0.0.2", http="loopback"))
        self.assertEqual(url("http://10.0.0.2", http="private"), "http://10.0.0.2")
        self.assertIsNone(url("http://203.0.113.9.nip.io", http="private"))

    def test_setting_fails_closed(self):
        default = "https://api.example.com"
        unset = self.context()
        self.assertEqual(sdk.endpoint_setting(unset, "baseUrl", ("X_URL",), default), default)
        refused = self.context(env={"X_URL": "http://api.example.com"})
        self.assertIsNone(sdk.endpoint_setting(refused, "baseUrl", ("X_URL",), default))
        chosen = self.context(config={"baseUrl": "eu.example.com"})
        self.assertEqual(sdk.endpoint_setting(chosen, "baseUrl", (), default, bare_host=True), "https://eu.example.com")


class WindowSpanTest(unittest.TestCase):
    """How long a window runs, for the even-pace marker."""

    def span(self, **raw):
        return _helper().normalize_window(raw, "x", "X")

    def test_length_from_label(self):
        self.assertEqual(self.span(label="5h", used_percentage=1)["windowMinutes"], 300)
        self.assertEqual(self.span(label="Opus 7d", used_percentage=1)["windowMinutes"], 10080)
        self.assertEqual(self.span(label="30m", used_percentage=1)["windowMinutes"], 30)

    def test_stated_length_wins(self):
        item = self.span(label="Session", used_percentage=1, limit_window_seconds=18000)
        self.assertEqual(item["windowMinutes"], 300)

    def test_monthly_allowances(self):
        self.assertEqual(self.span(label="Month", used=1, limit=5)["period"], "month")
        self.assertEqual(self.span(label="API", used=1, limit=5, period="month")["period"], "month")
        unknown = self.span(label="Vibe Code", used=1, limit=5)
        self.assertNotIn("period", unknown)
        self.assertNotIn("windowMinutes", unknown)


class ContextTest(ProviderTestCase):
    provider = ""

    def test_secret_order(self):
        ctx = self.context(config={"apiKey": " cfg "}, env={"K": "env"})
        self.assertEqual(ctx.secret("apiKey", env=("K",)), "cfg")
        ctx = self.context(env={"K": "env"})
        self.assertEqual(ctx.secret("apiKey", env=("K",)), "env")
        ctx = self.context(files={".config/x/key": "\n  filed  \nsecond\n"})
        self.assertEqual(ctx.secret("apiKey", files=("~/.config/x/key",)), "filed")
        self.assertIsNone(self.context().secret("apiKey", env=("K",)))

    def test_pasted_cookie_wins_and_needs_a_session_cookie(self):
        ctx = self.context(config={"cookie": "Cookie: a=1; session=2"}, browser_cookie="session=browser")
        self.assertEqual(ctx.cookie(["x.com"], ["session"]), "a=1; session=2")
        ctx = self.context(config={"cookie": "a=1"})
        self.assertIsNone(ctx.cookie(["x.com"], ["session"]))

    def test_chunked_session_cookie_counts_as_the_session(self):
        ctx = self.context(config={"cookie": "Session.0=a; session.1=b"})
        self.assertEqual(ctx.cookie(["x.com"], ["session"]), "Session.0=a; session.1=b")
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie="session.0=a")
        self.assertEqual(ctx.cookie(["x.com"], ["session"]), "session.0=a")

    def test_browser_cookies_only_when_opted_in(self):
        ctx = self.context(browser_cookie="session=b")
        self.assertIsNone(ctx.cookie(["x.com"], ["session"]))
        ctx = self.context(settings={"browserCookies": {"enabled": True}}, browser_cookie="session=b")
        self.assertEqual(ctx.cookie(["x.com"], ["session"]), "session=b")
        ctx = self.context(config={"cookieSource": "manual"}, settings={"browserCookies": {"enabled": True}},
                           browser_cookie="session=b")
        self.assertIsNone(ctx.cookie(["x.com"], ["session"]))

    def test_request_builds_headers_and_body(self):
        ctx = self.context(routes={"POST https://example.com/q": {"ok": True}})
        response = ctx.post("https://example.com/q", json_body={"a": 1}, bearer="t", params={"x": "1 2"})
        self.assertEqual(response.data, {"ok": True})
        sent = self.transport.requests[0]
        self.assertEqual(sent["url"], "https://example.com/q?x=1+2")
        self.assertEqual(sent["body"], b'{"a":1}')
        self.assertEqual(sent["headers"]["Authorization"], "Bearer t")

    def test_write_private_is_atomic_and_user_only(self):
        ctx = self.context()
        target = ctx.cache_home / "limit-widget" / "x.json"
        self.assertTrue(ctx.write_private(target, "one"))
        self.assertTrue(ctx.write_private(target, "two"))
        self.assertEqual(target.read_text(), "two")
        self.assertEqual(os.stat(target).st_mode & 0o777, 0o600)
        self.assertEqual([path.name for path in target.parent.iterdir()], ["x.json"])

    def test_run_uses_the_runner(self):
        ctx = self.context(commands={"tool usage --json": (0, {"left": 3})})
        result = ctx.run(["tool", "usage", "--json"])
        self.assertEqual(json.loads(result.stdout), {"left": 3})
        self.assertEqual(ctx.which("tool"), "/usr/bin/tool")
        self.assertIsNone(ctx.run(["missing"]))


class LoaderTest(unittest.TestCase):
    """The helper's side: discovery, parallel fetch, and absent rows."""

    def run_helper(self, modules, providers_json=None, extra_env=None):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            directory = base / "providers"
            directory.mkdir()
            for name in ("__init__.py", "_sdk.py", "_cookies.py"):
                (directory / name).write_text((ROOT / "package/contents/tools/providers" / name).read_text())
            for name, source in modules.items():
                (directory / f"{name}.py").write_text(source)
            config = base / "config"
            (config / "limit-widget").mkdir(parents=True)
            if providers_json is not None:
                (config / "limit-widget/providers.json").write_text(json.dumps(providers_json))
            # Only what Python and the network guard need: no credential or
            # data directory of the machine running the tests gets through.
            keep = ("PATH", "PYTHONPATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")
            env = {name: os.environ[name] for name in keep if name in os.environ}
            env.update({
                "HOME": str(base),
                "XDG_CONFIG_HOME": str(config),
                "XDG_DATA_HOME": str(base / "data"),
                "XDG_STATE_HOME": str(base / "state"),
                "XDG_CACHE_HOME": str(base / "cache"),
                "LIMIT_WIDGET_PROVIDERS_DIR": str(directory),
                "LIMIT_WIDGET_CODEXBAR": str(base / "no-codexbar"),
                "LIMIT_WIDGET_NO_STATUS": "1",
            })
            env.update(extra_env or {})
            completed = subprocess.run([sys.executable, str(HELPER), "--json"], env=env, capture_output=True,
                                       text=True, timeout=60, check=True)
            return {p["id"]: p for p in json.loads(completed.stdout)["providers"]}

    MODULE = (
        "from ._sdk import ok, window\n"
        "SPEC = {'id': '%s', 'name': 'Demo', 'url': 'https://example.com', 'defaultDetail': 'Set it up'}\n"
        "def fetch(ctx):\n"
        "    if not ctx.secret('apiKey'):\n"
        "        return None\n"
        "    return ok([window('m', 'Month', used=1, limit=4)])\n"
    )

    def test_unconfigured_module_has_no_row(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"})
        self.assertNotIn("demo", rows)
        self.assertIn("codex", rows)

    def test_configured_module_reports(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKey": "k"}}})
        self.assertEqual(rows["demo"]["state"], "ok")
        self.assertEqual(rows["demo"]["windows"][0]["remaining"], 3)
        self.assertEqual(rows["demo"]["symbol"], "codex-generic-symbolic.svg")

    def test_named_but_unconfigured_module_reads_not_configured(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKye": "typo"}}})
        self.assertEqual(rows["demo"]["state"], "unsupported")
        self.assertEqual(rows["demo"]["detail"], "Set it up")

    def test_configured_usage_url_must_be_a_web_address(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"},
                               {"providers": {"demo": {"apiKey": "k", "url": "file:///etc/passwd"},
                                              "codex": {"url": "javascript:alert(1)"}}})
        self.assertEqual(rows["demo"]["url"], "https://example.com")
        self.assertTrue(rows["codex"]["url"].startswith("https://"))
        rows = self.run_helper({"demo": self.MODULE % "demo"},
                               {"providers": {"demo": {"apiKey": "k", "url": "https://dash.example.org/usage"}}})
        self.assertEqual(rows["demo"]["url"], "https://dash.example.org/usage")

    def test_disabled_module_is_skipped(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKey": "k", "enabled": False}}})
        self.assertNotIn("demo", rows)

    def test_crashing_and_broken_modules_are_contained(self):
        crashing = self.MODULE.replace("return ok(", "raise RuntimeError('boom'); return ok(") % "crash"
        rows = self.run_helper(
            {"crash": crashing, "broken": "this is not python", "native": self.MODULE % "codex"},
            {"providers": {"crash": {"apiKey": "k"}}},
        )
        self.assertEqual(rows["crash"]["state"], "error")
        self.assertNotIn("broken", rows)
        # A module may not take over a native collector's id.
        self.assertEqual(rows["codex"]["name"], "ChatGPT")

    def test_disable_auto_skips_module_fetches(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKey": "k"}}},
                               {"LIMIT_WIDGET_DISABLE_AUTO": "1"})
        self.assertEqual(rows["demo"]["state"], "unsupported")

    def test_text_report(self):
        helper = _helper()
        report = helper.text_report({"providers": [{
            "name": "Demo", "state": "ok", "detail": "Pro plan",
            "status": {"indicator": "minor", "description": "Degraded"},
            "windows": [{"label": "5h", "unit": "percent", "remaining": 40, "limit": 100},
                        {"label": "Month", "unit": "count", "remaining": 4.25, "limit": 10, "currency": "USD"}],
            "balances": [{"label": "Credits", "amount": 3, "unit": "credits"}],
        }, {"name": "Off", "state": "unauthenticated", "windows": [], "balances": []}]})
        self.assertEqual(report.splitlines(), [
            "Demo  [minor: Degraded]",
            "  5h             40% left",
            "  Month          $4.25 / $10.00 left",
            "  Credits        3 credits",
            "  Pro plan",
            "Off",
            "  unauthenticated",
        ])

    def test_text_report_puts_an_overdraft_sign_before_the_symbol(self):
        helper = _helper()
        report = helper.text_report({"providers": [{
            "name": "Demo", "state": "ok",
            "windows": [],
            "balances": [{"label": "Credits", "amount": -5, "currency": "USD"},
                         {"label": "Top-up", "amount": -1234.5, "currency": "EUR"},
                         {"label": "Other", "amount": -2, "currency": "CHF"}],
        }]})
        self.assertEqual(report.splitlines(), [
            "Demo",
            "  Credits        -$5.00",
            "  Top-up         -€1,234.50",
            "  Other          -2.00 CHF",
        ])

    def test_list_providers(self):
        completed = subprocess.run([sys.executable, str(HELPER), "--list-providers"], capture_output=True,
                                   text=True, timeout=60, check=True)
        self.assertIn("codex", completed.stdout)
        completed = subprocess.run([sys.executable, str(HELPER), "--list-providers", "--json"], capture_output=True,
                                   text=True, timeout=60, check=True)
        catalog = {item["id"]: item for item in json.loads(completed.stdout)["providers"]}
        self.assertTrue(catalog["claude"]["builtin"])
        self.assertEqual(set(catalog["codex"]), {"id", "name", "symbol", "url", "auth", "setup", "values", "builtin"})


if __name__ == "__main__":
    unittest.main()
