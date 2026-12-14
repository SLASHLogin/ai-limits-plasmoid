#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser cookie import: the crypto primitives, Firefox, and Chromium.

Every browser profile and wallet here is fake, built under a temporary home;
the real user's browsers and keyrings are never touched.
"""

import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from testkit import FakeRunner, load

cookies = load("_cookies")

HAVE_CRYPTOGRAPHY = bool(cookies._cryptography())

# FIPS-197 appendix C.1 (AES-128 single block).
FIPS_KEY = bytes(range(16))
FIPS_PLAIN = bytes.fromhex("00112233445566778899aabbccddeeff")
FIPS_CIPHER = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")

# NIST SP 800-38A F.2.1/F.2.2 (CBC-AES128).
CBC_KEY = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
CBC_IV = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
CBC_PLAIN = bytes.fromhex(
    "6bc1bee22e409f96e93d7e117393172a"
    "ae2d8a571e03ac9c9eb76fac45af8e51"
    "30c81c46a35ce411e5fbc1191a0a52ef"
    "f69f2445df4f9b17ad2b417be66c3710"
)
CBC_CIPHER = bytes.fromhex(
    "7649abac8119b246cee98e9b12e9197d"
    "5086cb9b507219ee95db113a917678b2"
    "73bed6b8e3c1743b7116e69e22229516"
    "3ff1caa1681fac09120eca307586e1a7"
)


class PrimitivesTest(unittest.TestCase):
    def backends(self):
        yield True
        if HAVE_CRYPTOGRAPHY:
            yield False

    def test_fips197_block(self):
        for pure in self.backends():
            with self.subTest(pure=pure):
                self.assertEqual(cookies.aes128_cbc_encrypt(FIPS_KEY, bytes(16), FIPS_PLAIN, pure=pure), FIPS_CIPHER)
                self.assertEqual(cookies.aes128_cbc_decrypt(FIPS_KEY, bytes(16), FIPS_CIPHER, pure=pure), FIPS_PLAIN)

    def test_sp800_38a_cbc(self):
        for pure in self.backends():
            with self.subTest(pure=pure):
                self.assertEqual(cookies.aes128_cbc_encrypt(CBC_KEY, CBC_IV, CBC_PLAIN, pure=pure), CBC_CIPHER)
                self.assertEqual(cookies.aes128_cbc_decrypt(CBC_KEY, CBC_IV, CBC_CIPHER, pure=pure), CBC_PLAIN)

    def test_rejects_partial_blocks(self):
        with self.assertRaises(ValueError):
            cookies.aes128_cbc_decrypt(CBC_KEY, CBC_IV, b"short", pure=True)
        with self.assertRaises(ValueError):
            cookies.aes128_cbc_decrypt(b"short key", CBC_IV, CBC_CIPHER, pure=True)

    def test_chromium_key_derivation(self):
        # The well-known Linux "peanuts" key every Chromium v10 cookie uses.
        self.assertEqual(cookies.pbkdf2_key(b"peanuts").hex(), "fd621fe5a2b402539dfa147ca9272778")

    def test_pkcs7(self):
        for size in (0, 1, 15, 16, 17):
            data = bytes(range(size))
            padded = cookies.pkcs7_pad(data)
            self.assertEqual(len(padded) % 16, 0)
            self.assertEqual(cookies.pkcs7_unpad(padded), data)
        self.assertIsNone(cookies.pkcs7_unpad(b""))
        self.assertIsNone(cookies.pkcs7_unpad(bytes(16)))
        self.assertIsNone(cookies.pkcs7_unpad(b"a" * 14 + b"\x01\x02"))
        self.assertIsNone(cookies.pkcs7_unpad(b"a" * 15 + b"\x11"))


FUTURE = int(time.time()) + 30 * 86400
PAST = int(time.time()) - 86400
ENABLED = {"browserCookies": {"enabled": True}}

FIREFOX_SCHEMA = """CREATE TABLE moz_cookies (
    id INTEGER PRIMARY KEY, originAttributes TEXT NOT NULL DEFAULT '', name TEXT,
    value TEXT, host TEXT, path TEXT, expiry INTEGER, lastAccessed INTEGER,
    creationTime INTEGER, isSecure INTEGER, isHttpOnly INTEGER,
    inBrowserElement INTEGER DEFAULT 0, sameSite INTEGER DEFAULT 0,
    rawSameSite INTEGER DEFAULT 0, schemeMap INTEGER DEFAULT 0)"""


def pairs(header):
    return dict(part.split("=", 1) for part in header.split("; ")) if header else {}


class CookieTestCase(unittest.TestCase):
    """A throwaway home directory with fake browser profiles in it."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name) / "home"
        self.home.mkdir()
        # Every temporary copy the reader makes lands here, so the tests can
        # check that none is left behind.
        self.scratch = Path(directory.name) / "tmp"
        self.scratch.mkdir()
        saved = tempfile.tempdir
        tempfile.tempdir = str(self.scratch)
        self.addCleanup(setattr, tempfile, "tempdir", saved)
        self.runner = FakeRunner({})
        self.env = {}

    def tearDown(self):
        self.assertEqual(list(self.scratch.iterdir()), [], "a temporary cookie copy was left behind")

    def read(self, domains, required=(), settings=ENABLED):
        return cookies.read_cookie_header(
            domains, required, settings, home=self.home, runner=self.runner, env=self.env)

    # -- Firefox ------------------------------------------------------------

    def firefox(self, profile, rows, *, root=".mozilla/firefox", ini=None, schema=FIREFOX_SCHEMA):
        """A Firefox profile directory with a cookies.sqlite holding `rows`
        of (host, name, value, expiry[, originAttributes])."""
        base = self.home / root
        directory = base / profile
        directory.mkdir(parents=True, exist_ok=True)
        if ini is not None:
            (base / "profiles.ini").write_text(ini, encoding="utf-8")
        connection = sqlite3.connect(directory / "cookies.sqlite")
        connection.execute(schema)
        for row in rows:
            host, name, value, expiry = row[:4]
            origin = row[4] if len(row) > 4 else ""
            connection.execute(
                "INSERT INTO moz_cookies (originAttributes, name, value, host, path, expiry) VALUES (?, ?, ?, ?, '/', ?)",
                (origin, name, value, host, expiry))
        connection.commit()
        connection.close()
        return directory


class FirefoxTest(CookieTestCase):
    def test_domain_matching_and_specificity(self):
        self.firefox("a.default", [
            (".example.com", "sid", "parent", FUTURE),
            ("example.com", "host_only", "h", FUTURE),
            ("api.example.com", "sid", "specific", FUTURE),
            ("deep.api.example.com", "deep", "x", FUTURE),
            ("notexample.com", "other", "x", FUTURE),
            (".com", "tld", "x", FUTURE),
        ])
        self.assertEqual(pairs(self.read(["api.example.com"])), {"sid": "specific", "host_only": "h"})
        self.assertEqual(pairs(self.read(["example.com"])), {"sid": "parent", "host_only": "h"})
        self.assertEqual(pairs(self.read([".EXAMPLE.com"])), {"sid": "parent", "host_only": "h"})
        self.assertIsNone(self.read(["unrelated.org"]))

    def test_expired_cookies_are_skipped(self):
        self.firefox("a.default", [
            ("example.com", "old", "x", PAST),
            ("example.com", "old_ms", "x", PAST * 1000),
            ("example.com", "new_ms", "1", FUTURE * 1000),
            ("example.com", "session", "2", 0),
        ])
        self.assertEqual(pairs(self.read(["example.com"])), {"new_ms": "1", "session": "2"})

    def test_required_cookie(self):
        self.firefox("a.default", [("example.com", "theme", "dark", FUTURE)])
        self.assertIsNone(self.read(["example.com"], ["session"]))
        self.assertEqual(self.read(["example.com"], ["session", "theme"]), "theme=dark")
        self.assertEqual(self.read(["example.com"]), "theme=dark")

    def test_first_profile_with_the_session_wins(self):
        ini = "[Profile0]\nName=work\nIsRelative=1\nPath=w.work\nDefault=1\n\n[Profile1]\nName=home\nIsRelative=1\nPath=h.home\n"
        self.firefox("w.work", [("example.com", "theme", "work", FUTURE)], ini=ini)
        self.firefox("h.home", [("example.com", "session", "home", FUTURE), ("example.com", "theme", "home", FUTURE)])
        # The default profile is asked first, but lacks the session.
        self.assertEqual(pairs(self.read(["example.com"], ["session"])), {"session": "home", "theme": "home"})
        self.assertEqual(self.read(["example.com"]), "theme=work")

    def test_install_default_beats_profile_default(self):
        ini = ("[Install4F96D1932A9F858E]\nDefault=b.used\nLocked=1\n\n"
               "[Profile0]\nName=old\nIsRelative=1\nPath=a.old\nDefault=1\n\n"
               "[Profile1]\nName=used\nIsRelative=1\nPath=b.used\n")
        self.firefox("a.old", [("example.com", "sid", "old", FUTURE)], ini=ini)
        self.firefox("b.used", [("example.com", "sid", "used", FUTURE)])
        self.assertEqual(self.read(["example.com"]), "sid=used")

    def test_most_recent_profile_without_profiles_ini(self):
        older = self.firefox("a.one", [("example.com", "sid", "older", FUTURE)])
        self.firefox("b.two", [("example.com", "sid", "newer", FUTURE)])
        os.utime(older / "cookies.sqlite", (1, 1))
        self.assertEqual(self.read(["example.com"]), "sid=newer")

    def test_profile_setting(self):
        ini = "[Profile0]\nName=work\nIsRelative=1\nPath=w.work\nDefault=1\n\n[Profile1]\nName=home\nIsRelative=1\nPath=h.home\n"
        self.firefox("w.work", [("example.com", "sid", "work", FUTURE)], ini=ini)
        self.firefox("h.home", [("example.com", "sid", "home", FUTURE)])
        for profile, expected in (("h.home", "sid=home"), ("home", "sid=home"), ("work", "sid=work"), ("nope", None)):
            settings = {"browserCookies": {"enabled": True, "profile": profile}}
            self.assertEqual(self.read(["example.com"], settings=settings), expected, profile)

    def test_other_install_locations(self):
        for root in (".config/mozilla/firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox",
                     "snap/firefox/common/.mozilla/firefox"):
            with self.subTest(root=root):
                directory = self.firefox("x.default", [("example.com", "sid", root, FUTURE)], root=root)
                self.assertEqual(self.read(["example.com"]), f"sid={root}")
                (directory / "cookies.sqlite").unlink()

    def test_containers_and_partitioned_cookies(self):
        self.firefox("a.default", [
            ("example.com", "sid", "container", FUTURE, "^userContextId=2"),
            ("example.com", "sid", "default", FUTURE),
            ("example.com", "third", "party", FUTURE, "^partitionKey=%28https%2Cother.com%29"),
        ])
        self.assertEqual(self.read(["example.com"]), "sid=default")

    def test_reads_the_write_ahead_log_of_a_running_browser(self):
        directory = self.firefox("a.default", [])
        live = sqlite3.connect(directory / "cookies.sqlite")
        self.addCleanup(live.close)
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("INSERT INTO moz_cookies (name, value, host, expiry) VALUES ('sid', 'fresh', 'example.com', ?)", (FUTURE,))
        live.commit()
        self.assertTrue((directory / "cookies.sqlite-wal").is_file())
        self.assertEqual(self.read(["example.com"]), "sid=fresh")

    def test_disabled_or_empty_requests(self):
        self.firefox("a.default", [("example.com", "sid", "x", FUTURE)])
        self.assertIsNone(self.read(["example.com"], settings={}))
        self.assertIsNone(self.read(["example.com"], settings={"browserCookies": {"enabled": "yes"}}))
        self.assertIsNone(self.read([]))
        self.assertIsNone(self.read(["example.com"], settings={"browserCookies": {"enabled": True, "browsers": ["chrome"]}}))

    def test_unsafe_values_are_dropped(self):
        self.firefox("a.default", [("example.com", "a", "x;evil=1", FUTURE), ("example.com", "b", "line\nbreak", FUTURE),
                                   ("example.com", "ok", "fine", FUTURE)])
        self.assertEqual(self.read(["example.com"]), "ok=fine")

    def test_malformed_databases_are_skipped(self):
        ini = "[Profile0]\nName=a\nIsRelative=1\nPath=a.garbage\nDefault=1\n\n[Profile1]\nName=b\nIsRelative=1\nPath=b.notable\n\n[Profile2]\nName=c\nIsRelative=1\nPath=c.good\n"
        garbage = self.home / ".mozilla/firefox/a.garbage"
        garbage.mkdir(parents=True)
        (garbage / "cookies.sqlite").write_bytes(b"not a database at all" * 100)
        self.firefox("b.notable", [], schema="CREATE TABLE other (x)")
        self.firefox("c.good", [("example.com", "sid", "ok", FUTURE)], ini=ini)
        self.assertEqual(self.read(["example.com"]), "sid=ok")
        (self.home / ".mozilla/firefox/profiles.ini").write_bytes(b"\xff\xfe[[[ broken")
        self.assertEqual(self.read(["example.com"]), "sid=ok")


if __name__ == "__main__":
    unittest.main()
