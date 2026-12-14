#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 SLASHLogin
# SPDX-License-Identifier: GPL-3.0-or-later
"""Browser cookie import: the crypto primitives, Firefox, and Chromium.

Every browser profile and wallet here is fake, built under a temporary home;
the real user's browsers and keyrings are never touched.
"""

import unittest

from testkit import load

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


if __name__ == "__main__":
    unittest.main()
