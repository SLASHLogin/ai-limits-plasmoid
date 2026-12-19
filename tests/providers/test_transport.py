#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""The real HTTP transport's guards: plain HTTP and redirects.

The redirect handler is exercised directly, so no socket is opened.
"""

import unittest
from urllib.error import HTTPError
from urllib.request import Request

from testkit import _helper, sdk

SECRET_HEADERS = {"Authorization": "Bearer secret", "Cookie": "session=secret", "X-Api-Key": "secret",
                  "User-Agent": "limit-widget", "Accept": "application/json"}


def redirect(handler, url, target, code=302):
    request = Request(url, headers=dict(SECRET_HEADERS))
    return handler.redirect_request(request, None, code, "Found", {}, target)


class refused:
    """assertRaises(HTTPError) that also closes the error, as the transport does."""

    def __init__(self, test):
        self.context = test.assertRaises(HTTPError)

    def __enter__(self):
        return self.context.__enter__()

    def __exit__(self, *exc):
        handled = self.context.__exit__(*exc)
        # Only a caught HTTPError is there to close; anything else must
        # surface as itself.
        if handled:
            self.context.exception.close()
        return handled


class SdkTransportTest(unittest.TestCase):
    def setUp(self):
        self.handler = sdk.GuardedRedirectHandler()

    def test_same_origin_redirect_keeps_credentials(self):
        moved = redirect(self.handler, "https://api.example.com/a", "https://api.example.com/b")
        self.assertEqual(moved.get_header("Authorization"), "Bearer secret")

    def test_cross_origin_redirect_drops_credentials(self):
        moved = redirect(self.handler, "https://console.example.com/billing", "https://login.example.net/")
        names = {key.lower() for key in moved.headers}
        self.assertEqual(names, {"user-agent", "accept"})

    def test_port_change_is_another_origin(self):
        moved = redirect(self.handler, "https://api.example.com/a", "https://api.example.com:8443/a")
        self.assertIsNone(moved.get_header("Authorization"))

    def test_https_to_http_is_refused(self):
        with refused(self):
            redirect(self.handler, "https://api.example.com/a", "http://api.example.com/a")

    def test_plain_http_redirect_to_a_public_host_is_refused(self):
        with refused(self):
            redirect(self.handler, "http://127.0.0.1:4000/a", "http://example.com/a")
        moved = redirect(self.handler, "http://127.0.0.1:4000/a", "http://127.0.0.1:4000/b")
        self.assertEqual(moved.get_header("Authorization"), "Bearer secret")

    def test_transport_refuses_plain_http_to_public_hosts_without_connecting(self):
        response = sdk.urllib_transport("GET", "http://example.com/usage", {}, None, 1)
        self.assertEqual((response.status, response.error), (0, "Refusing plain HTTP to a public host"))
        response = sdk.urllib_transport("GET", "file:///etc/passwd", {}, None, 1)
        self.assertEqual(response.error, "Refusing a non-HTTP URL")

    def test_malformed_redirects_and_urls_fail_the_request(self):
        for target in ("https://example.com:99999/", "https://[bad/"):
            with refused(self):
                redirect(self.handler, "https://api.example.com/a", target)
        response = sdk.urllib_transport("GET", "https://[::1", {}, None, 1)
        self.assertEqual((response.status, response.error), (0, "Refusing a malformed URL"))
        for url in ("https://example.com:abc/", "https://example.com/a b"):
            response = sdk.urllib_transport("GET", url, {}, None, 1)
            self.assertEqual(response.status, 0, url)
            self.assertIsNotNone(response.error, url)

    def test_an_explicit_default_port_is_the_same_origin(self):
        moved = redirect(self.handler, "https://api.example.com/a", "https://api.example.com:443/b")
        self.assertEqual(moved.get_header("Authorization"), "Bearer secret")

    def test_plain_http_hosts(self):
        for host in ("localhost", "127.0.0.1", "::1", "10.0.0.2", "192.168.1.5", "nas.local", "fe80::1"):
            self.assertTrue(sdk.plain_http_allowed(host), host)
        for host in ("example.com", "8.8.8.8", "local", "", None):
            self.assertFalse(sdk.plain_http_allowed(host), host)

    def test_loopback_transport_refuses_non_loopback_and_redirects(self):
        from unittest import mock

        with mock.patch.object(sdk, "_loopback_opener", side_effect=AssertionError("must refuse before connecting")):
            for url in ("https://example.com/rpc", "http://10.0.0.2:4000/rpc", "file:///etc/passwd", "https://[::1"):
                response = sdk.loopback_transport("POST", url, {}, b"{}", 1)
                self.assertEqual(response.status, 0, url)
                self.assertTrue((response.error or "").startswith("Refusing"), (url, response.error))
        self.assertIsNone(sdk.NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere"))

    def test_loopback_transport_catches_incomplete_read_on_http_error_body(self):
        from http.client import IncompleteRead
        from unittest import mock

        class TruncatedError(HTTPError):
            def read(self, *args, **kwargs):
                raise IncompleteRead(b"partial")

        closed = []

        class FakeFp:
            def close(self):
                closed.append(True)

        class Opener:
            def open(self, request, timeout):
                raise TruncatedError(request.full_url, 502, "Bad Gateway", {}, FakeFp())

        with mock.patch.object(sdk, "_loopback_opener", return_value=Opener()):
            response = sdk.loopback_transport("POST", "https://127.0.0.1:4443/rpc", {}, b"{}", 1)
        self.assertEqual((response.status, response.body, response.error), (502, b"", None))
        self.assertEqual(closed, [True])

    def test_loopback_transport_catches_non_http_replies_and_uses_no_redirect(self):
        from http.client import HTTPException
        from unittest import mock

        handlers = []

        class Opener:
            def open(self, request, timeout):
                raise HTTPException("not HTTP")

        def fake_build_opener(*given):
            handlers.extend(given)
            return Opener()

        with mock.patch.object(sdk, "build_opener", side_effect=fake_build_opener):
            response = sdk.loopback_transport("POST", "https://127.0.0.1:1/rpc", {}, b"{}", 1)
        self.assertEqual((response.status, response.error), (0, "network request failed"))
        self.assertEqual(len([h for h in handlers if isinstance(h, sdk.NoRedirect)]), 1)


class HelperTransportTest(unittest.TestCase):
    def setUp(self):
        self.handler = _helper().GuardedRedirectHandler()

    def test_cross_origin_redirect_drops_the_session(self):
        moved = redirect(self.handler, "https://admin.mistral.ai/subscription", "https://auth.mistral.ai/login")
        self.assertIsNone(moved.get_header("Cookie"))
        self.assertEqual(moved.get_header("User-agent"), "limit-widget")

    def test_malformed_redirect_is_refused_not_raised(self):
        with refused(self):
            redirect(self.handler, "https://chatgpt.com/a", "https://chatgpt.com:99999/")
        moved = redirect(self.handler, "https://chatgpt.com/a", "https://chatgpt.com:443/b")
        self.assertEqual(moved.get_header("Authorization"), "Bearer secret")

    def test_malformed_url_is_a_failed_request(self):
        helper = _helper()
        # Each is refused before any connection is made: bad IPv6, a
        # non-numeric or out-of-range port, a space in the path.
        for url in ("https://[::1", "https://example.com:abc/", "https://127.0.0.1:99999/",
                    "https://example.com/a b"):
            self.assertEqual(helper.http_json(url, {})[2:], (0, "Network request failed"), url)
            self.assertEqual(helper.http_text(url, {})[1:], (0, "Network request failed"), url)

    def test_same_origin_keeps_and_http_is_refused(self):
        moved = redirect(self.handler, "https://chatgpt.com/a", "https://chatgpt.com/b")
        self.assertEqual(moved.get_header("Authorization"), "Bearer secret")
        with refused(self):
            redirect(self.handler, "https://chatgpt.com/a", "http://chatgpt.com/a")


if __name__ == "__main__":
    unittest.main()
