"""Cipher tests: RC4 round-trip and the keystream-length boundary (F-15)."""

from __future__ import annotations

import unittest

from mizink.crypto import Cipher

TEST_TOKEN = "00112233445566778899aabb"


class CipherTests(unittest.TestCase):
    def test_round_trip(self):
        cipher = Cipher.from_token(TEST_TOKEN)
        body = b"hello world" * 10
        self.assertEqual(cipher.crypt(cipher.crypt(body)), body)

    def test_token_cipher_extends_for_long_body(self):
        # A body longer than the default span (1024) must not IndexError; the
        # token cipher regenerates a longer keystream on demand.
        cipher = Cipher.from_token(TEST_TOKEN)
        body = bytes(range(256)) * 8  # 2048 bytes
        self.assertEqual(cipher.crypt(cipher.crypt(body)), body)

    def test_keystream_cipher_raises_clear_error(self):
        # A recovered keystream is fixed bytes: exceeding it is a clean error,
        # never a bare IndexError.
        cipher = Cipher.from_keystream(bytes(928))
        with self.assertRaises(ValueError) as ctx:
            cipher.crypt(bytes(929))
        self.assertIn("keystream", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
