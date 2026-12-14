# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in import of session cookies from local browser profiles.

Only consulted when providers.json carries {"browserCookies": {"enabled":
true}}; a pasted Cookie header always wins over it. Supported: Firefox
(plaintext values).

Cookie values are never logged, printed, or written anywhere but a private
temporary copy of the browser's database, which is deleted straight after.
"""

from __future__ import annotations

import configparser
import hashlib
import os
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Tuple, Union

from ._sdk import subprocess_runner


# --- AES-128-CBC and PBKDF2 --------------------------------------------------
#
# Chromium on Linux encrypts cookie values with AES-128-CBC. The widget ships
# without dependencies, so `cryptography` is used when it happens to be
# installed and a small pure-Python AES-128 (FIPS-197) otherwise. Values are a
# few hundred bytes at most, so speed does not matter.


def pbkdf2_key(password: bytes, iterations: int = 1) -> bytes:
    """Chromium's Linux OSCrypt key: PBKDF2-HMAC-SHA1, "saltysalt", 16 bytes."""
    return hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", iterations, 16)


def _xtime(value: int) -> int:
    value <<= 1
    return (value ^ 0x11B) if value & 0x100 else value


def _tables() -> tuple[list[int], list[int], dict[int, list[int]]]:
    exp, log = [0] * 512, [0] * 256
    value = 1
    for power in range(255):
        exp[power] = exp[power + 255] = value
        log[value] = power
        value ^= _xtime(value)  # times 3, a generator of GF(2^8)*
    sbox, inverse = [0] * 256, [0] * 256
    for byte in range(256):
        item = exp[255 - log[byte]] if byte else 0
        result = item
        for _ in range(4):
            item = ((item << 1) | (item >> 7)) & 0xFF
            result ^= item
        result ^= 0x63
        sbox[byte] = result
        inverse[result] = byte

    def times(factor: int) -> list[int]:
        return [exp[log[byte] + log[factor]] if byte else 0 for byte in range(256)]

    return sbox, inverse, {factor: times(factor) for factor in (2, 3, 9, 11, 13, 14)}


_SBOX, _INV_SBOX, _MUL = _tables()


def _expand_key(key: bytes) -> list[list[int]]:
    if len(key) != 16:
        raise ValueError("AES-128 needs a 16-byte key")
    words = [list(key[index:index + 4]) for index in range(0, 16, 4)]
    rcon = 1
    for index in range(4, 44):
        word = list(words[index - 1])
        if index % 4 == 0:
            word = [_SBOX[byte] for byte in word[1:] + word[:1]]
            word[0] ^= rcon
            rcon = _xtime(rcon)
        words.append([a ^ b for a, b in zip(words[index - 4], word)])
    return [sum(words[round_ * 4:round_ * 4 + 4], []) for round_ in range(11)]


def _encrypt_block(keys: list[list[int]], block: bytes) -> bytes:
    m2, m3 = _MUL[2], _MUL[3]
    state = [a ^ b for a, b in zip(block, keys[0])]
    for round_ in range(1, 11):
        state = [_SBOX[byte] for byte in state]
        state = [state[(index + 4 * (index % 4)) % 16] for index in range(16)]  # ShiftRows
        if round_ < 10:
            mixed = []
            for column in range(0, 16, 4):
                a0, a1, a2, a3 = state[column:column + 4]
                mixed += [
                    m2[a0] ^ m3[a1] ^ a2 ^ a3,
                    a0 ^ m2[a1] ^ m3[a2] ^ a3,
                    a0 ^ a1 ^ m2[a2] ^ m3[a3],
                    m3[a0] ^ a1 ^ a2 ^ m2[a3],
                ]
            state = mixed
        state = [a ^ b for a, b in zip(state, keys[round_])]
    return bytes(state)


def _decrypt_block(keys: list[list[int]], block: bytes) -> bytes:
    m9, m11, m13, m14 = _MUL[9], _MUL[11], _MUL[13], _MUL[14]
    state = [a ^ b for a, b in zip(block, keys[10])]
    for round_ in range(9, -1, -1):
        state = [state[(index - 4 * (index % 4)) % 16] for index in range(16)]  # InvShiftRows
        state = [_INV_SBOX[byte] for byte in state]
        state = [a ^ b for a, b in zip(state, keys[round_])]
        if round_:
            mixed = []
            for column in range(0, 16, 4):
                a0, a1, a2, a3 = state[column:column + 4]
                mixed += [
                    m14[a0] ^ m11[a1] ^ m13[a2] ^ m9[a3],
                    m9[a0] ^ m14[a1] ^ m11[a2] ^ m13[a3],
                    m13[a0] ^ m9[a1] ^ m14[a2] ^ m11[a3],
                    m11[a0] ^ m13[a1] ^ m9[a2] ^ m14[a3],
                ]
            state = mixed
    return bytes(state)


_CRYPTOGRAPHY: Any = None


def _cryptography() -> Any:
    """The `cryptography` Cipher pieces, or False when it is not usable."""
    global _CRYPTOGRAPHY
    if _CRYPTOGRAPHY is None:
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

            _CRYPTOGRAPHY = (Cipher, algorithms, modes)
        except Exception:  # noqa: BLE001 - any import trouble means "not installed"
            _CRYPTOGRAPHY = False
    return _CRYPTOGRAPHY


def _check(key: bytes, iv: bytes, data: bytes) -> None:
    if len(key) != 16 or len(iv) != 16 or len(data) % 16:
        raise ValueError("AES-128-CBC needs a 16-byte key and IV and whole blocks")


def aes128_cbc_decrypt(key: bytes, iv: bytes, data: bytes, *, pure: bool = False) -> bytes:
    """Raw AES-128-CBC decryption (padding left in place)."""
    _check(key, iv, data)
    library = False if pure else _cryptography()
    if library:
        cipher, algorithms, modes = library
        decryptor = cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return decryptor.update(data) + decryptor.finalize()
    keys = _expand_key(key)
    out = bytearray()
    previous = iv
    for offset in range(0, len(data), 16):
        block = data[offset:offset + 16]
        out += bytes(a ^ b for a, b in zip(_decrypt_block(keys, block), previous))
        previous = block
    return bytes(out)


def aes128_cbc_encrypt(key: bytes, iv: bytes, data: bytes, *, pure: bool = False) -> bytes:
    """Raw AES-128-CBC encryption (the caller pads). Used by the tests."""
    _check(key, iv, data)
    library = False if pure else _cryptography()
    if library:
        cipher, algorithms, modes = library
        encryptor = cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return encryptor.update(data) + encryptor.finalize()
    keys = _expand_key(key)
    out = bytearray()
    previous = iv
    for offset in range(0, len(data), 16):
        previous = _encrypt_block(keys, bytes(a ^ b for a, b in zip(data[offset:offset + 16], previous)))
        out += previous
    return bytes(out)


def pkcs7_pad(data: bytes) -> bytes:
    size = 16 - len(data) % 16
    return data + bytes([size]) * size


def pkcs7_unpad(data: bytes) -> bytes | None:
    """The data without its PKCS#7 padding, or None when the padding is bad."""
    if not data or len(data) % 16:
        return None
    size = data[-1]
    if not 1 <= size <= 16 or data[-size:] != bytes([size]) * size:
        return None
    return data[:-size]


# --- the reader ----------------------------------------------------------------

DEFAULT_BROWSERS = ("firefox", "chrome", "chromium", "brave", "edge", "vivaldi", "opera")
ALIASES = {
    "google-chrome": "chrome",
    "google chrome": "chrome",
    "brave-browser": "brave",
    "microsoft-edge": "edge",
    "msedge": "edge",
    "mozilla firefox": "firefox",
}

# A row from a cookie database: host, name, expiry as a Unix time (None for
# a session cookie), a tie-break (lower wins), and the value or a callable
# that produces it (Chromium decrypts lazily, only rows that match).
Row = Tuple[str, str, Optional[float], int, Union[str, Callable[[], Optional[str]]]]


@dataclass
class Profile:
    names: set[str]  # what the "profile" setting may call it
    database: Path
    rows: Callable[[sqlite3.Connection], list[Row]]


def read_cookie_header(
    domains: Sequence[str],
    required: Sequence[str],
    settings: Mapping[str, Any],
    *,
    home: Path | None = None,
    runner: Any = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """A Cookie header for `domains`, from the first browser holding a session.

    `required` lists cookie names, any one of which makes a profile count;
    with none, any matching cookie does. Never raises: a browser that cannot
    be read simply has no session.
    """
    try:
        return _read(domains, required, settings, home, runner, env)
    except Exception:  # noqa: BLE001 - a broken profile must not break a provider
        return None


def _read(domains: Sequence[str], required: Sequence[str], settings: Mapping[str, Any],
          home: Path | None, runner: Any, env: Mapping[str, str] | None) -> str | None:
    preference = settings.get("browserCookies") if isinstance(settings, Mapping) else None
    if not isinstance(preference, Mapping) or preference.get("enabled") is not True:
        return None
    wanted = [domain for domain in (_domain(item) for item in domains) if domain]
    if not wanted:
        return None
    required = [str(name) for name in required if name]
    profile = preference.get("profile")
    profile = profile.strip() if isinstance(profile, str) and profile.strip() else None
    environment = os.environ if env is None else env
    base = Path(home) if home is not None else Path.home()
    now = time.time()
    for browser in _browser_order(preference.get("browsers")):
        for candidate in _profiles(browser, base, environment, runner or subprocess_runner):
            if profile and profile not in candidate.names:
                continue
            picked = _pick(_load(candidate), wanted, now)
            if picked and (not required or any(name in picked for name in required)):
                return "; ".join(f"{name}={value}" for name, value in picked.items())
    return None


def _domain(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].split(":", 1)[0].strip(".")


def _browser_order(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return list(DEFAULT_BROWSERS)
    order: list[str] = []
    for item in value:
        name = str(item).strip().lower()
        name = ALIASES.get(name, name)
        if name in DEFAULT_BROWSERS and name not in order:
            order.append(name)
    return order


def _config_home(home: Path, env: Mapping[str, str]) -> Path:
    value = env.get("XDG_CONFIG_HOME", "")
    return Path(value) if value and Path(value).is_absolute() else home / ".config"


def _unique(paths: Iterable[Path]) -> list[Path]:
    seen: list[Path] = []
    for path in paths:
        if path not in seen:
            seen.append(path)
    return seen


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _match(host: str, wanted: Sequence[str]) -> tuple[int, int] | None:
    """How well a cookie host fits the domains (lower is better), or None.

    ".example.com" and "example.com" both match example.com and any of its
    subdomains; among cookies of one name the longest host wins.
    """
    name = host.strip().lower().lstrip(".")
    if not name:
        return None
    for index, domain in enumerate(wanted):
        if domain == name or ("." in name and domain.endswith("." + name)):
            return index, -len(name)
    return None


def _usable(name: str, value: str) -> bool:
    if not name or any(char in name for char in "=; \t\r\n"):
        return False
    return not any(char in value for char in ";\r\n\0")


def _pick(rows: Iterable[Row], wanted: Sequence[str], now: float) -> dict[str, str]:
    """The best unexpired matching cookie of each name."""
    candidates: dict[str, list[tuple[tuple[int, int, int], Any]]] = {}
    for host, name, expires, tiebreak, value in rows:
        if not isinstance(host, str) or not isinstance(name, str):
            continue
        if expires is not None and expires <= now:
            continue
        fit = _match(host, wanted)
        if fit is not None:
            candidates.setdefault(name, []).append(((fit[0], fit[1], tiebreak), value))
    picked: dict[str, str] = {}
    for name, options in candidates.items():
        for _, value in sorted(options, key=lambda option: option[0]):
            text = value() if callable(value) else value
            if isinstance(text, str) and text and _usable(name, text):
                picked[name] = text
                break
    return picked


def _load(profile: Profile) -> list[Row]:
    """Rows from a private copy of the profile's cookie database.

    Browsers keep the database locked (Firefox exclusively) while running,
    so it is copied, with its write-ahead log, into a 0700 temporary
    directory that is removed again before this returns.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="ailimits-cookies-") as directory:
            copy = Path(directory) / "cookies.sqlite"
            shutil.copyfile(profile.database, copy)
            wal = profile.database.with_name(profile.database.name + "-wal")
            if wal.is_file():
                shutil.copyfile(wal, copy.with_name(copy.name + "-wal"))
            connection = sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)
            try:
                return profile.rows(connection)
            finally:
                connection.close()
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return []


def _profiles(browser: str, home: Path, env: Mapping[str, str], runner: Any) -> list[Profile]:
    if browser == "firefox":
        return _firefox_profiles(home, env)
    return []


# --- Firefox -----------------------------------------------------------------


def _firefox_roots(home: Path, env: Mapping[str, str]) -> list[Path]:
    return _unique([
        home / ".mozilla/firefox",
        _config_home(home, env) / "mozilla/firefox",  # the newer XDG location
        home / ".config/mozilla/firefox",
        home / ".var/app/org.mozilla.firefox/.mozilla/firefox",
        home / ".var/app/org.mozilla.firefox/config/mozilla/firefox",
        home / "snap/firefox/common/.mozilla/firefox",
    ])


def _firefox_profiles(home: Path, env: Mapping[str, str]) -> list[Profile]:
    """Profiles in preference order: each install's default, the profile
    marked Default=1, then the rest by most recent cookie activity."""
    found: dict[Path, tuple[int, set[str]]] = {}

    def add(path: Path, rank: int, name: str | None = None) -> None:
        old_rank, names = found.get(path, (rank, {path.name}))
        if name:
            names.add(name)
        found[path] = (min(rank, old_rank), names)

    for root in _firefox_roots(home, env):
        if not root.is_dir():
            continue
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str  # type: ignore[assignment]
        try:
            parser.read(root / "profiles.ini", encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            pass
        for section in parser.sections():
            data = parser[section]
            if section.startswith("Install") and data.get("Default"):
                add(root / data["Default"], 0)
            elif section.startswith("Profile") and data.get("Path"):
                relative = data.get("IsRelative", "1").strip() != "0"
                path = root / data["Path"] if relative else Path(data["Path"])
                add(path, 1 if data.get("Default", "").strip() == "1" else 2, data.get("Name"))
        try:
            children = sorted(root.iterdir())
        except OSError:
            children = []
        for child in children:
            if (child / "cookies.sqlite").is_file():
                add(child, 3)
    ordered = sorted(found.items(), key=lambda item: (item[1][0], -_mtime(item[0] / "cookies.sqlite")))
    return [
        Profile(names, path / "cookies.sqlite", _firefox_rows)
        for path, (_, names) in ordered
        if (path / "cookies.sqlite").is_file()
    ]


def _firefox_rows(connection: sqlite3.Connection) -> list[Row]:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(moz_cookies)")}
    attributes = "originAttributes" if "originAttributes" in columns else "''"
    rows: list[Row] = []
    query = f"SELECT host, name, value, expiry, {attributes} FROM moz_cookies"
    for host, name, value, expiry, origin in connection.execute(query):
        origin = origin if isinstance(origin, str) else ""
        if "partitionKey=" in origin:
            continue  # a third-party (partitioned) copy, not the site's own session
        # Containers come after the default context.
        rows.append((host, name, _firefox_expiry(expiry), 1 if origin else 0, value))
    return rows


def _firefox_expiry(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    # Recent Firefox versions store milliseconds; older ones seconds.
    return value / 1000 if value > 100_000_000_000 else float(value)
