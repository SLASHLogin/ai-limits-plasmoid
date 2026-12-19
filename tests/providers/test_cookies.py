#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser cookie import: the crypto primitives, Firefox, and Chromium.

Every browser profile and wallet here is fake, built under a temporary home;
the real user's browsers and keyrings are never touched.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from testkit import FakeRunner, load, sdk

cookies = load("_cookies")

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: F401
except Exception:  # noqa: BLE001 - as in _cookies: any import trouble means "not installed"
    HAVE_CRYPTOGRAPHY = False
else:
    HAVE_CRYPTOGRAPHY = True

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


CHROMIUM_SCHEMA = """
CREATE TABLE meta (key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
CREATE TABLE cookies (creation_utc INTEGER NOT NULL DEFAULT 0, host_key TEXT NOT NULL,
    top_frame_site_key TEXT NOT NULL DEFAULT '', name TEXT NOT NULL, value TEXT NOT NULL,
    encrypted_value BLOB NOT NULL, path TEXT NOT NULL, expires_utc INTEGER NOT NULL,
    is_secure INTEGER NOT NULL DEFAULT 1, is_httponly INTEGER NOT NULL DEFAULT 1,
    last_access_utc INTEGER NOT NULL DEFAULT 0, has_expires INTEGER NOT NULL DEFAULT 1);
"""


def encrypt(value, host, prefix, password, *, version=24):
    """A cookie value encrypted the way Chromium on Linux stores it."""
    plain = value.encode("utf-8")
    if version >= 24:
        plain = hashlib.sha256(host.encode("utf-8")).digest() + plain
    key = cookies.pbkdf2_key(password.encode("utf-8"))
    return prefix + cookies.aes128_cbc_encrypt(key, b" " * 16, cookies.pkcs7_pad(plain), pure=True)


V10 = (b"v10", "peanuts")
CHROME = ".config/google-chrome"
SECRET_CHROME = "secret-tool lookup application chrome"
KWALLET_CHROME = "kwallet-query --read-password Chrome Safe Storage --folder Chrome Keys kdewallet"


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
        cookies.clear_caches()
        self.addCleanup(cookies.clear_caches)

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

    # -- Chromium -----------------------------------------------------------

    def chromium(self, root, profile, rows, *, version=24, network=True, local_state=None, schema=CHROMIUM_SCHEMA):
        """A Chromium-family profile under ~/<root>/<profile> holding `rows` of
        (host, name, value, expiry, how) where how is "plain", or a
        (prefix, password) pair to encrypt with."""
        directory = self.home / root / profile
        database = directory / ("Network/Cookies" if network else "Cookies")
        database.parent.mkdir(parents=True, exist_ok=True)
        if local_state is not None:
            (self.home / root / "Local State").write_text(json.dumps(local_state), encoding="utf-8")
        connection = sqlite3.connect(database)
        connection.executescript(schema)
        connection.execute("INSERT INTO meta VALUES ('version', ?)", (str(version),))
        for host, name, value, expiry, how in rows:
            encrypted = b""
            if how != "plain":
                encrypted, value = encrypt(value, host, *how, version=version), ""
            expires = (expiry + cookies.WINDOWS_EPOCH_OFFSET) * 1_000_000 if expiry else 0
            connection.execute(
                "INSERT INTO cookies (host_key, name, value, encrypted_value, path, expires_utc) VALUES (?, ?, ?, ?, '/', ?)",
                (host, name, value, encrypted, expires))
        connection.commit()
        connection.close()
        return database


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

    def test_a_run_copies_each_database_once(self):
        """Forty web providers asking in one refresh must not copy the
        cookie database forty times; a database that changes is read again."""
        directory = self.firefox("a.default", [("example.com", "sid", "1", FUTURE)])
        copies = []
        real = cookies.shutil.copyfile
        with mock.patch.object(cookies.shutil, "copyfile", side_effect=lambda *a: copies.append(a) or real(*a)):
            self.assertEqual(self.read(["example.com"]), "sid=1")
            self.assertIsNone(self.read(["other.example.org"]))
            self.assertEqual(len(copies), 1)
            connection = sqlite3.connect(directory / "cookies.sqlite")
            connection.execute("UPDATE moz_cookies SET value = '22'")
            connection.commit()
            connection.close()
            os.utime(directory / "cookies.sqlite", ns=(1, 1))
            self.assertEqual(self.read(["example.com"]), "sid=22")
            self.assertEqual(len(copies), 2)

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


class ChromiumTest(CookieTestCase):
    def test_v10_with_and_without_the_host_digest(self):
        for version in (23, 24):
            with self.subTest(version=version):
                self.chromium(CHROME, f"Profile {version}", [
                    (".example.com", "sid", f"secret-{version}", FUTURE, V10),
                    ("example.com", "plain", "visible", FUTURE, "plain"),
                ], version=version)
                self.assertEqual(pairs(self.read(["example.com"])), {"sid": f"secret-{version}", "plain": "visible"})
                (self.home / CHROME / f"Profile {version}/Network/Cookies").unlink()
        self.assertEqual(self.runner.calls, [], "v10 needs no wallet")

    def test_v11_from_secret_service(self):
        self.runner = FakeRunner({SECRET_CHROME: "s3cr3t-pw"})
        self.chromium(CHROME, "Default", [("example.com", "sid", "from-keyring", FUTURE, (b"v11", "s3cr3t-pw"))])
        self.assertEqual(self.read(["example.com"]), "sid=from-keyring")
        self.assertEqual([" ".join(call) for call in self.runner.calls], [SECRET_CHROME])

    def test_v11_from_kwallet_on_plasma(self):
        self.env = {"XDG_CURRENT_DESKTOP": "KDE"}
        self.runner = FakeRunner({KWALLET_CHROME: "kde-pw\n", SECRET_CHROME: "wrong"})
        self.chromium(CHROME, "Default", [("example.com", "sid", "from-kwallet", FUTURE, (b"v11", "kde-pw"))], version=20)
        self.assertEqual(self.read(["example.com"]), "sid=from-kwallet")
        self.assertEqual([" ".join(call) for call in self.runner.calls], [KWALLET_CHROME])

    def test_brave_uses_its_own_wallet_entry(self):
        self.env = {"XDG_CURRENT_DESKTOP": "KDE"}
        self.runner = FakeRunner({
            "kwallet-query --read-password Brave Safe Storage --folder Brave Keys kdewallet": "brave-pw"})
        self.chromium(".config/BraveSoftware/Brave-Browser", "Default",
                      [("example.com", "sid", "brave", FUTURE, (b"v11", "brave-pw"))])
        self.assertEqual(self.read(["example.com"]), "sid=brave")

    def test_edge_tries_each_keyring_name(self):
        self.runner = FakeRunner({
            "secret-tool lookup application chromium": "chromium-pw",
            "secret-tool lookup application microsoft-edge": "edge-pw"})
        self.chromium(".config/microsoft-edge", "Default", [("example.com", "sid", "edge", FUTURE, (b"v11", "edge-pw"))])
        self.assertEqual(self.read(["example.com"]), "sid=edge")

    def test_locked_or_missing_wallet_yields_nothing(self):
        self.chromium(CHROME, "Default", [("example.com", "sid", "locked", FUTURE, (b"v11", "pw"))])
        for commands in ({}, {SECRET_CHROME: (1, "", "locked")}, {SECRET_CHROME: "wrong-password"},
                         {KWALLET_CHROME: "Failed to read entry Chrome Safe Storage value from the kdewallet wallet."}):
            with self.subTest(commands=commands):
                cookies.clear_caches()
                self.runner = FakeRunner(commands)
                self.assertIsNone(self.read(["example.com"]))

        def explode(*_):
            raise OSError("no such tool")

        cookies.clear_caches()
        self.runner = explode
        self.assertIsNone(self.read(["example.com"]))

    def test_wallet_is_asked_once_per_process(self):
        calls = []
        # The first reader holds the wallet query open until every reader
        # has reached the key cache, so all four contend for it at once.
        waiting = threading.Condition()
        arrived = [0]
        release = threading.Event()

        class CountingLock:
            def __init__(self):
                self.lock = threading.Lock()

            def __enter__(self):
                with waiting:
                    arrived[0] += 1
                    waiting.notify_all()
                return self.lock.__enter__()

            def __exit__(self, *exc):
                return self.lock.__exit__(*exc)

        def held_runner(argv, timeout, stdin, env):
            calls.append(argv)
            release.wait(timeout=10)
            return sdk.CommandResult(0, "pw", "") if argv[0] == "secret-tool" else None

        self.runner = held_runner
        self.chromium(CHROME, "Default", [("example.com", "sid", "shared", FUTURE, (b"v11", "pw"))])
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.read(["example.com"]))) for _ in range(4)]
        with mock.patch.object(cookies, "_KEY_LOCK", CountingLock()):
            for thread in threads:
                thread.start()
            with waiting:
                self.assertTrue(waiting.wait_for(lambda: arrived[0] >= 4, timeout=10))
            release.set()
            for thread in threads:
                thread.join()
        self.assertEqual(results, ["sid=shared"] * 4)
        self.assertEqual(self.read(["example.com"]), "sid=shared")
        self.assertEqual(len(calls), 1)

    def test_expiry_and_domains(self):
        self.chromium(CHROME, "Default", [
            ("example.com", "old", "x", PAST, V10),
            ("example.com", "session", "s", 0, V10),
            ("other.org", "sid", "x", FUTURE, V10),
        ])
        self.assertEqual(self.read(["example.com"]), "session=s")

    def test_browser_order(self):
        self.firefox("a.default", [("example.com", "sid", "firefox", FUTURE)])
        self.chromium(CHROME, "Default", [("example.com", "sid", "chrome", FUTURE, V10)])
        self.chromium(".config/chromium", "Default", [("example.com", "sid", "chromium", FUTURE, V10)])
        self.assertEqual(self.read(["example.com"]), "sid=firefox")
        for browsers, expected in ((["chrome", "firefox"], "sid=chrome"), (["Chromium"], "sid=chromium"),
                                   (["google-chrome"], "sid=chrome"), (["opera"], None)):
            settings = {"browserCookies": {"enabled": True, "browsers": browsers}}
            self.assertEqual(self.read(["example.com"], settings=settings), expected, browsers)

    def test_required_cookie_may_be_chunked(self):
        self.firefox("a.default", [("example.com", "Session.0", "a", FUTURE), ("example.com", "Session.1", "b", FUTURE)])
        self.assertEqual(pairs(self.read(["example.com"], ["session"])), {"Session.0": "a", "Session.1": "b"})

    def test_required_cookie_falls_through_to_the_next_browser(self):
        self.firefox("a.default", [("example.com", "theme", "dark", FUTURE)])
        self.chromium(CHROME, "Default", [("example.com", "session", "chrome", FUTURE, V10)])
        self.assertEqual(self.read(["example.com"], ["session"]), "session=chrome")

    def test_profile_order_and_setting(self):
        self.chromium(CHROME, "Default", [("example.com", "sid", "default", FUTURE, V10)],
                      local_state={"profile": {"last_used": "Profile 2"}})
        self.chromium(CHROME, "Profile 2", [("example.com", "sid", "two", FUTURE, V10)], network=False)
        self.assertEqual(self.read(["example.com"]), "sid=two")
        settings = {"browserCookies": {"enabled": True, "profile": "Default"}}
        self.assertEqual(self.read(["example.com"], settings=settings), "sid=default")
        (self.home / CHROME / "Local State").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.read(["example.com"]), "sid=default")

    def test_opera_keeps_its_profile_in_the_root(self):
        self.chromium(".config", "opera", [("example.com", "sid", "opera", FUTURE, V10)])
        self.assertEqual(self.read(["example.com"]), "sid=opera")

    def test_flatpak_and_xdg_config_home(self):
        self.chromium(".var/app/com.google.Chrome/config/google-chrome", "Default",
                      [("example.com", "sid", "flatpak", FUTURE, V10)])
        self.assertEqual(self.read(["example.com"]), "sid=flatpak")
        self.chromium("elsewhere/chromium", "Default", [("example.com", "sid", "xdg", FUTURE, V10)])
        self.env = {"XDG_CONFIG_HOME": str(self.home / "elsewhere")}
        settings = {"browserCookies": {"enabled": True, "browsers": ["chromium"]}}
        self.assertEqual(self.read(["example.com"], settings=settings), "sid=xdg")

    def test_malformed_databases_and_values(self):
        garbage = self.home / CHROME / "Default/Network/Cookies"
        garbage.parent.mkdir(parents=True)
        garbage.write_bytes(b"\x00garbage" * 200)
        self.chromium(CHROME, "Profile 1", [], schema="CREATE TABLE meta (key, value);")
        self.chromium(CHROME, "Profile 2", [
            ("example.com", "bad_length", "x", FUTURE, V10),
            ("example.com", "unknown_prefix", "x", FUTURE, (b"v20", "peanuts")),
            ("example.com", "sid", "good", FUTURE, V10),
        ], version=24)
        database = self.home / CHROME / "Profile 2/Network/Cookies"
        connection = sqlite3.connect(database)
        connection.execute("UPDATE cookies SET encrypted_value = X'7631301234' WHERE name = 'bad_length'")
        connection.execute("UPDATE meta SET value = 'not a number'")
        connection.commit()
        connection.close()
        # Without a readable version the host digest is not stripped, so the
        # value is not valid UTF-8 and is dropped rather than garbled.
        self.assertIsNone(self.read(["example.com"]))
        connection = sqlite3.connect(database)
        connection.execute("UPDATE meta SET value = '24'")
        connection.commit()
        connection.close()
        # Same size, and possibly the same clock tick: mark the change.
        os.utime(database, ns=(1, 1))
        self.assertEqual(self.read(["example.com"]), "sid=good")

    def test_never_raises(self):
        self.assertIsNone(cookies.read_cookie_header(["example.com"], [], None))
        self.assertIsNone(cookies.read_cookie_header(None, None, ENABLED, home=self.home))
        self.assertIsNone(self.read(["example.com"], settings={"browserCookies": {"enabled": True, "browsers": 7}}))

    def test_drops_non_ascii_and_control_char_cookies(self):
        self.firefox("a.default", [
            ("example.com", "sid", "valid-token", FUTURE),
            ("example.com", "emoji", "ok✓", FUTURE),
            ("example.com", "ctl_val", "a\x07b", FUTURE),
            ("example.com", "bad\x00name", "x", FUTURE),
            ("example.com", "ctl\x1fname", "x", FUTURE),
        ])
        self.assertEqual(self.read(["example.com"]), "sid=valid-token")

    def test_kwallet_forces_c_messages_locale(self):
        seen_envs = []

        def recording_runner(argv, timeout, stdin, env):
            seen_envs.append((argv[0], env))
            if argv[0] == "kwallet-query":
                # Simulate a localized error only if LC_MESSAGES/LANGUAGE wasn't forced to C.
                if env.get("LC_MESSAGES") != "C" or env.get("LANGUAGE") != "C" or "LC_ALL" in env:
                    return sdk.CommandResult(0, "Fehler beim Lesen des Eintrags\n", "")
                return sdk.CommandResult(0, "Failed to read entry Chrome Safe Storage\n", "")
            return sdk.CommandResult(0, "secret-service-pw\n", "")

        self.env = {"XDG_CURRENT_DESKTOP": "KDE", "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8"}
        self.runner = recording_runner
        self.chromium(CHROME, "Default", [
            ("example.com", "sid", "from-fallback", FUTURE, (b"v11", "secret-service-pw")),
        ])
        self.assertEqual(self.read(["example.com"]), "sid=from-fallback")
        kwallet_env = dict(seen_envs)["kwallet-query"]
        self.assertEqual(kwallet_env["LC_MESSAGES"], "C")
        self.assertEqual(kwallet_env["LANGUAGE"], "C")
        self.assertNotIn("LC_ALL", kwallet_env)
        self.assertEqual(kwallet_env["LC_CTYPE"], "de_DE.UTF-8")

    def test_chromium_skips_partitioned_third_party_cookies(self):
        self.chromium(CHROME, "Default", [
            ("example.com", "sid", "first-party", FUTURE, V10),
        ])
        database = self.home / CHROME / "Default/Network/Cookies"
        connection = sqlite3.connect(database)
        connection.execute(
            "INSERT INTO cookies (host_key, top_frame_site_key, name, value, encrypted_value, path, expires_utc) "
            "VALUES ('example.com', 'https://other.org', 'third', 'nope', X'', '/', ?)",
            ((FUTURE + cookies.WINDOWS_EPOCH_OFFSET) * 1_000_000,),
        )
        connection.commit()
        connection.close()
        self.assertEqual(self.read(["example.com"]), "sid=first-party")


class ContextTest(CookieTestCase):
    """The reader as the helper wires it into a provider's Context."""

    def test_end_to_end(self):
        self.runner = FakeRunner({SECRET_CHROME: "pw"})
        self.chromium(CHROME, "Default", [
            (".claude.ai", "sessionKey", "sk-ant-sid01-test", FUTURE, (b"v11", "pw")),
            ("claude.ai", "lastActiveOrg", "org-1", FUTURE, V10),
        ])
        settings = {"browserCookies": {"enabled": True, "browsers": ["chrome"]}}

        def context(config=None, settings=settings):
            return sdk.Context(
                "claude", config or {}, settings=settings, env={}, home=self.home, runner=self.runner,
                cookie_reader=lambda domains, required: cookies.read_cookie_header(
                    domains, required, settings, home=self.home, runner=self.runner, env=self.env))

        header = context().cookie(["claude.ai"], ["sessionKey"])
        self.assertEqual(pairs(header), {"sessionKey": "sk-ant-sid01-test", "lastActiveOrg": "org-1"})
        self.assertIsNone(context().cookie(["claude.ai"], ["missing"]))
        self.assertEqual(context({"cookie": "sessionKey=pasted"}).cookie(["claude.ai"], ["sessionKey"]), "sessionKey=pasted")
        self.assertIsNone(context(settings={}).cookie(["claude.ai"], ["sessionKey"]))
        self.assertIsNone(context({"cookieSource": "manual"}).cookie(["claude.ai"], ["sessionKey"]))


if __name__ == "__main__":
    unittest.main()
