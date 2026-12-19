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

    def test_cookie_rejects_newlines(self):
        ctx = self.context(config={"cookie": "session=abc\r\nX: y"})
        self.assertIsNone(ctx.cookie(["x.com"]))
        ctx = sdk.Context(
            "test",
            {},
            settings={"browserCookies": {"enabled": True}},
            cookie_reader=lambda domains, required: "session=abc\r\nX: y",
        )
        self.assertIsNone(ctx.cookie(["x.com"]))

    def test_write_in_place_preserves_inode_and_file_lock_runs(self):
        ctx = self.context(files={".auth.json": '{"token":"old"}'})
        target = ctx.path("~/.auth.json")
        link = ctx.path("~/.auth-link.json")
        os.link(target, link)
        inode_before = target.stat().st_ino
        with ctx.file_lock("~/.auth.json.lock"):
            self.assertTrue(ctx.write_in_place(target, '{"token":"new"}'))
        self.assertEqual(target.stat().st_ino, inode_before)
        self.assertEqual(link.read_text(), '{"token":"new"}')

    def test_process_alive_rejects_invalid_non_positive_and_unowned_pids(self):
        from unittest import mock

        self.assertTrue(sdk.default_process_alive(os.getpid()))
        self.assertFalse(sdk.default_process_alive(2 ** 40))
        with mock.patch.object(os, "kill") as kill:
            for bad in (True, False, 0, -1, -123):
                self.assertFalse(sdk.default_process_alive(bad))
            kill.assert_not_called()
        with mock.patch.object(os, "kill", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertFalse(sdk.default_process_alive(1))

    def test_context_loopback_post_and_process_inspection(self):
        ctx = self.context(
            routes={"POST https://127.0.0.1:4443/rpc": {"ok": True}},
            alive_pids={42},
            process_cmdlines={42: b"/opt/antigravity/language_server\x00"},
        )
        self.assertTrue(ctx.process_alive(42))
        self.assertFalse(ctx.process_alive(99))
        self.assertEqual(ctx.process_cmdline(42), b"/opt/antigravity/language_server\x00")
        self.assertIsNone(ctx.process_cmdline(99))
        response = ctx.loopback_post("https://127.0.0.1:4443/rpc", json_body={"a": 1})
        self.assertEqual(response.data, {"ok": True})


class LoaderTest(unittest.TestCase):
    """The helper's side: discovery, parallel fetch, and absent rows."""

    def run_helper_raw(self, modules, providers_json=None, extra_env=None, args=("--json",)):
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
            return subprocess.run([sys.executable, str(HELPER), *args], env=env, capture_output=True,
                                  text=True, timeout=60, check=True).stdout

    def run_helper(self, modules, providers_json=None, extra_env=None):
        stdout = self.run_helper_raw(modules, providers_json, extra_env, args=("--json",))
        return {p["id"]: p for p in json.loads(stdout)["providers"]}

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
        self.assertEqual(rows, {})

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
                               {"providers": {"demo": {"apiKey": "k", "url": "file:///etc/passwd"}}})
        self.assertEqual(rows["demo"]["url"], "https://example.com")
        rows = self.run_helper({"demo": self.MODULE % "demo"},
                               {"providers": {"demo": {"apiKey": "k", "url": "javascript:alert(1)"}}})
        self.assertEqual(rows["demo"]["url"], "https://example.com")
        rows = self.run_helper({"demo": self.MODULE % "demo"},
                               {"providers": {"demo": {"apiKey": "k", "url": "https://dash.example.org/usage"}}})
        self.assertEqual(rows["demo"]["url"], "https://dash.example.org/usage")

    def test_disabled_module_is_skipped(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKey": "k", "enabled": False}}})
        self.assertNotIn("demo", rows)

    def test_disabled_module_is_not_resurrected_by_codexbar(self):
        with tempfile.TemporaryDirectory() as temp:
            fake_cli = Path(temp) / "fake-codexbar"
            fake_cli.write_text(
                "#!/bin/sh\n"
                "printf '%s' '{\"providers\":[{\"provider\":\"demo\",\"usage\":{\"primary\":{\"usedPercent\":20,\"windowMinutes\":300}}}]}'\n",
                encoding="utf-8",
            )
            fake_cli.chmod(0o755)
            rows = self.run_helper(
                {"demo": self.MODULE % "demo"},
                {"providers": {"demo": {"apiKey": "k", "enabled": False}}},
                {"LIMIT_WIDGET_CODEXBAR": str(fake_cli)},
            )
            self.assertNotIn("demo", rows)
            self.assertNotIn("codexbar:demo", rows)

    def test_crashing_and_broken_modules_are_contained(self):
        crashing = self.MODULE.replace("return ok(", "raise RuntimeError('boom'); return ok(") % "crash"
        rows = self.run_helper(
            {"crash": crashing, "broken": "this is not python", "okmod": self.MODULE % "okmod"},
            {"providers": {"crash": {"apiKey": "k"}, "okmod": {"apiKey": "k"}}},
        )
        self.assertEqual(rows["crash"]["state"], "error")
        self.assertNotIn("broken", rows)
        self.assertEqual(rows["okmod"]["state"], "ok")

    def test_disable_auto_skips_module_fetches(self):
        rows = self.run_helper({"demo": self.MODULE % "demo"}, {"providers": {"demo": {"apiKey": "k"}}},
                               {"LIMIT_WIDGET_DISABLE_AUTO": "1"})
        self.assertEqual(rows["demo"]["state"], "unsupported")

    def test_module_without_sdk_import_loads_cleanly(self):
        standalone = (
            "SPEC = {'id': 'plain', 'name': 'Plain', 'url': 'https://example.com'}\n"
            "def fetch(ctx):\n"
            "    if not ctx.secret('apiKey'):\n"
            "        return None\n"
            "    return {'state': 'ok', 'windows': [{'id': 'm', 'label': 'Month', 'used': 1, 'limit': 4}]}\n"
        )
        rows = self.run_helper({"plain": standalone}, {"providers": {"plain": {"apiKey": "k"}}})
        self.assertEqual(rows["plain"]["state"], "ok")
        self.assertEqual(rows["plain"]["windows"][0]["remaining"], 3)

    def test_flat_providers_json_does_not_leak_sibling_secrets_into_settings(self):
        probe = (
            "SPEC = {'id': 'probe', 'name': 'Probe', 'url': 'https://example.com'}\n"
            "def fetch(ctx):\n"
            "    return {'state': 'ok', 'detail': ','.join(sorted(ctx.settings)) or 'empty'}\n"
        )
        rows = self.run_helper(
            {"probe": probe},
            {
                "mistral": {"cookie": "secret-session=xyz"},
                "probe": {"apiKey": "my-key"},
                "browserCookies": {"enabled": False},
            },
        )
        self.assertEqual(rows["probe"]["state"], "ok")
        self.assertEqual(rows["probe"]["detail"], "browserCookies")
        self.assertNotIn("secret-session", json.dumps(rows))

    def test_zero_duration_label_does_not_emit_zero_window_minutes(self):
        item = _helper().normalize_window({"label": "0h", "used_percentage": 10}, "z", "0h")
        self.assertNotIn("windowMinutes", item)

    def test_window_period_month_propagates_through_normalize(self):
        raw = sdk.window("vibe", "Vibe Code", used_percent=100, period="month")
        self.assertEqual(raw["period"], "month")
        normalized = _helper().normalize_window(raw, "vibe", "Vibe Code")
        self.assertEqual(normalized["period"], "month")

    def test_nonexistent_providers_dir_override_disables_module_loading(self):
        from unittest import mock

        helper = _helper()
        with tempfile.TemporaryDirectory() as temp:
            missing = str(Path(temp) / "no-providers")
            with mock.patch.dict(os.environ, {"LIMIT_WIDGET_PROVIDERS_DIR": missing}):
                self.assertIsNone(helper.provider_directory())
                self.assertEqual(helper.load_provider_modules(), [])

    def test_always_show_order_and_independent_pools_metadata(self):
        first = (
            "SPEC = {'id': 'zeta', 'name': 'Zeta', 'url': 'https://example.com', "
            "'alwaysShow': True, 'order': 0, 'independentPools': True}\n"
            "def fetch(ctx): return None\n"
        )
        second = (
            "SPEC = {'id': 'alpha', 'name': 'Alpha', 'url': 'https://example.com', 'alwaysShow': True, 'order': 1}\n"
            "def fetch(ctx): return None\n"
        )
        rows = self.run_helper({"zeta": first, "alpha": second}, extra_env={"LIMIT_WIDGET_DISABLE_AUTO": "1"})
        ids = list(rows.keys())
        self.assertIn("zeta", ids)
        self.assertIn("alpha", ids)
        self.assertLess(ids.index("zeta"), ids.index("alpha"))
        self.assertEqual(rows["zeta"]["state"], "unsupported")
        self.assertTrue(rows["zeta"].get("independentPools"))
        self.assertNotIn("independentPools", rows["alpha"])

    def test_text_report(self):
        from datetime import datetime, timezone

        helper = _helper()
        now = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        soon = datetime(2026, 6, 1, 13, 30, tzinfo=timezone.utc)
        later = datetime(2026, 6, 3, 15, 0, tzinfo=timezone.utc)
        soon_local = datetime.fromtimestamp(soon.timestamp()).strftime("%H:%M")
        later_local = datetime.fromtimestamp(later.timestamp()).strftime("%d %b %H:%M")
        report = helper.text_report({"providers": [{
            "name": "Demo", "state": "ok", "detail": "Pro plan",
            "status": {"indicator": "minor", "description": "Degraded"},
            "windows": [
                {"label": "5h", "unit": "percent", "remaining": 40, "limit": 100,
                 "resetAt": "2026-06-01T14:00:00Z", "runsOutAt": soon.isoformat()},
                {"label": "7d", "unit": "percent", "remaining": 20, "limit": 100,
                 "resetAt": "2026-06-04T12:00:00Z", "runsOutAt": later.isoformat()},
                {"label": "Month", "unit": "count", "remaining": 4.25, "limit": 10, "currency": "USD",
                 "resetAt": "2026-06-01T12:25:00Z"},
                {"label": "Unlimited", "unit": "count", "remaining": None, "limit": None},
                {"label": "ZeroLimit", "unit": "count", "remaining": 0, "limit": 0},
            ],
            "balances": [
                {"label": "Credits", "amount": 3, "unit": "credits"},
                {"label": "Tokens", "amount": 1_000_000, "unit": "tokens"},
                {"label": "Fractional", "amount": 123456.78, "unit": "tokens"},
                {"label": "Bad", "amount": float("nan"), "currency": "USD"},
                {"label": "Bool", "amount": True, "unit": "credits"},
                {"amount": None},
            ],
        }, {
            "name": "Edge", "state": None, "status": {"indicator": ""},
            "windows": None, "balances": None,
        }, {
            "name": "IncidentNoDesc", "state": "ok", "status": {"indicator": "major"},
            "windows": [{"label": None, "unit": "percent", "remaining": 10, "limit": 100,
                         "resetAt": "2026-05-01T00:00:00Z", "runsOutAt": "2026-05-01T00:00:00Z"}],
            "balances": [],
        }, {
            "name": "Healthy", "state": "unauthenticated", "status": {"indicator": "none"},
            "windows": [], "balances": [],
        }]}, now=now)
        self.assertEqual(report.splitlines(), [
            "Demo  [minor: Degraded]",
            f"  5h             40% left  (runs out {soon_local}, resets in 2h)",
            f"  7d             20% left  (runs out {later_local}, resets in 3d)",
            "  Month          $4.25 / $10.00 left  (resets in 25min)",
            "  Unlimited      —",
            "  ZeroLimit      —",
            "  Credits        3 credits",
            "  Tokens         1000000 tokens",
            "  Fractional     123456.78 tokens",
            "  Bad            —",
            "  Bool           —",
            "  Balance        —",
            "  Pro plan",
            "Edge",
            "  unknown",
            "IncidentNoDesc  [major: incident]",
            "  Window         10% left",
            "Healthy",
            "  unauthenticated",
        ])

    def test_text_report_puts_an_overdraft_sign_before_the_symbol(self):
        helper = _helper()
        report = helper.text_report({"providers": [{
            "name": "Demo", "state": "ok",
            "windows": [],
            "balances": [{"label": "Credits", "amount": -5, "currency": "USD"},
                         {"label": "Top-up", "amount": -1234.5, "currency": "EUR"},
                         {"label": "Other", "amount": -2, "currency": "CHF"},
                         {"label": "TinyNeg", "amount": -0.001, "currency": "USD"},
                         {"label": "TinyUnit", "amount": -0.001, "unit": "credits"}],
        }]})
        self.assertEqual(report.splitlines(), [
            "Demo",
            "  Credits        -$5.00",
            "  Top-up         -€1,234.50",
            "  Other          -2.00 CHF",
            "  TinyNeg        $0.00",
            "  TinyUnit       0 credits",
        ])

    def test_cli_text_flag(self):
        stdout = self.run_helper_raw({"demo": self.MODULE % "demo"},
                                     {"providers": {"demo": {"apiKey": "k"}}},
                                     args=("--text",))
        self.assertEqual(stdout.splitlines(), ["Demo", "  Month          3 / 4 left"])

    def test_list_providers(self):
        completed = subprocess.run([sys.executable, str(HELPER), "--list-providers"], capture_output=True,
                                   text=True, timeout=60, check=True)
        self.assertIn("codex", completed.stdout)
        completed = subprocess.run([sys.executable, str(HELPER), "--list-providers", "--json"], capture_output=True,
                                   text=True, timeout=60, check=True)
        catalog = {item["id"]: item for item in json.loads(completed.stdout)["providers"]}
        self.assertTrue({"codex", "claude", "copilot", "mistral", "antigravity"}.issubset(catalog))
        self.assertTrue(catalog["claude"]["alwaysShow"])
        self.assertFalse(catalog["antigravity"]["alwaysShow"])
        self.assertFalse(catalog["cursor"]["alwaysShow"])
        self.assertEqual(set(catalog["codex"]), {"id", "name", "symbol", "url", "auth", "setup", "values", "alwaysShow"})


if __name__ == "__main__":
    unittest.main()
