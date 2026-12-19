#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for shared _web and _aliyun provider helper modules."""

import json
import unittest

from testkit import ProviderTestCase, load

sdk = load("_sdk")
web = load("_web")
aliyun = load("_aliyun")


class WebHelperTest(ProviderTestCase):
    provider = ""

    def test_curl_headers_and_url_parsing(self):
        capture = (
            "curl -H 'Origin: https://origin.example' "
            "'https://example.com/api/usage' "
            "-H 'Accept: application/json' "
            "-b 'session=tok123; theme=dark'"
        )
        self.assertTrue(web.is_curl(capture))
        self.assertEqual(web.curl_url(capture), "https://example.com/api/usage")
        self.assertEqual(web.curl_headers(capture), {
            "origin": "https://origin.example",
            "accept": "application/json",
            "cookie": "session=tok123; theme=dark",
        })

    def test_cookie_header_and_credentials_modes(self):
        ctx = self.context(config={
            "cookie": "curl https://example.com -H 'Cookie: sid=abc; other=1'",
            "sessionToken": "bare-tok",
        })
        self.assertEqual(web.cookie_header(ctx, ["example.com"], ["sid"]), "sid=abc; other=1")
        self.assertEqual(web.credentials(ctx, ["example.com"], ["sid"]), ["sid=abc; other=1", "bare-tok"])

        bare_ctx = self.context(config={"cookie": "only-a-token"})
        self.assertEqual(web.credentials(bare_ctx, ["example.com"]), ["only-a-token"])

        off_ctx = self.context(config={"cookie": "sid=abc", "cookieSource": "off"})
        self.assertEqual(web.credentials(off_ctx, ["example.com"]), [])

    def test_rejects_control_chars_and_empty_cookie_prefix(self):
        curl_ctx = self.context(config={"cookie": "curl https://example.com -H 'Cookie: sid=abc\r\nX: y'"})
        self.assertIsNone(web.cookie_header(curl_ctx, ["example.com"], ["sid"]))
        self.assertEqual(web.curl_headers("curl https://x -H 'Bad Name: 1' -H 'X-Ok: a\x07b' -b 's=1\x00'"), {})
        empty_prefix = self.context(config={"cookie": "curl https://example.com -H 'Cookie: Cookie:'"})
        self.assertIsNone(web.cookie_header(empty_prefix, ["example.com"]))
        bare_ctx = self.context(config={"cookie": "bad\ntoken", "sessionToken": "sec\r\nret"})
        self.assertEqual(web.credentials(bare_ctx, ["example.com"]), [])

    def test_web_failure_and_html_detection(self):
        self.assertEqual(web.web_failure(sdk.Response(status=401), "Demo")["state"], "unauthenticated")
        self.assertEqual(web.web_failure(sdk.Response(status=429), "Demo")["state"], "rateLimited")
        self.assertEqual(web.web_failure(sdk.Response(status=503), "Demo")["state"], "error")
        self.assertTrue(web.is_html(sdk.Response(status=200, body=b"<html>login</html>")))
        self.assertFalse(web.is_html(sdk.Response(status=200, body=b'{"ok":true}',
                                                 headers={"Content-Type": "application/json"})))


class AliyunHelperTest(ProviderTestCase):
    provider = ""

    def test_csrf_and_sec_token_extraction(self):
        self.assertEqual(
            aliyun.csrf_headers("login_aliyunid_csrf=cf1; other=1"),
            {"x-xsrf-token": "cf1", "x-csrf-token": "cf1"},
        )
        self.assertEqual(aliyun.csrf_headers("login_aliyunid_csrf=cf1\r\nX: y"), {})
        html = '<script>window.ALIYUN_CONSOLE_CONFIG = {"SEC_TOKEN":"tok_123"};</script>'
        self.assertEqual(aliyun.html_sec_token(html), "tok_123")
        self.assertIsNone(aliyun.html_sec_token('<script>SEC_TOKEN: "bad\nline"</script>'))
        self.assertEqual(
            aliyun.gateway_url("https://bailian.console.aliyun.com/", "a&b", "prod", "Get=1"),
            "https://bailian.console.aliyun.com/data/api.json?action=a%26b&product=prod&api=Get%3D1&_v=undefined",
        )
        ctx = self.context(routes={"GET https://bailian.console.aliyun.com?x=1": html})
        self.assertEqual(
            aliyun.resolve_sec_token(
                ctx, "sid=1", "https://bailian.console.aliyun.com?x=1",
                "https://bailian.console.aliyun.com/u", order=("html",), navigate=True,
            ),
            "tok_123",
        )
        self.assertEqual(self.transport.header(0, "Referer"), "https://bailian.console.aliyun.com/")

    def test_validated_payload_and_personal_usage(self):
        body = json.dumps({
            "code": "200",
            "data": {
                "per5HourPercentage": 0.25,
                "per5HourResetTime": 1767225600000,
                "per1WeekPercentage": 0.10,
                "per1WeekResetTime": 1767830400000,
            },
        }).encode()
        payload = aliyun.validated_payload("Demo", body)
        snap = aliyun.personal_usage(payload, {"specCode": "pro"}, default_plan="Plan")
        record = aliyun.token_plan_record(snap, "https://example.com")
        self.assertEqual(record["state"], "ok")
        self.assertEqual(record["detail"], "Pro")
        self.assertEqual([w["id"] for w in record["windows"]], ["5h", "7d"])
        self.assertEqual(record["windows"][0]["used_percentage"], 25.0)
        self.assertEqual(record["windows"][1]["used_percentage"], 10.0)

    def test_validated_payload_detects_auth_error(self):
        body = json.dumps({"code": "NeedLogin", "message": "not logged in"}).encode()
        with self.assertRaises(aliyun.ConsoleError) as caught:
            aliyun.validated_payload("Demo", body)
        self.assertEqual(caught.exception.kind, "login")


if __name__ == "__main__":
    unittest.main()
