# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in import of session cookies from local browser profiles.

Only consulted when providers.json carries {"browserCookies": {"enabled":
true}}; a pasted Cookie header always wins over it. Not implemented yet:
every lookup answers None, the same as a browser with no session.

Cookie values are never logged, printed, or written anywhere but a private
temporary copy of the browser's database, which is deleted straight after.
"""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence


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


def read_cookie_header(domains: Sequence[str], required: Sequence[str], settings: Mapping[str, Any]) -> str | None:
    """A Cookie header for `domains`, from the first browser holding a session."""
    return None
