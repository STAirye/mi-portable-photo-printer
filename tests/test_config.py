"""Config resolution tests: precedence, missing/malformed input, token/keystream."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from mizink import config
from mizink.crypto import Cipher

TEST_TOKEN = "00112233445566778899aabb"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("MIZINK_")}
        # MIZINK_CONFIG="" -> _config_path() == Path("") == Path("."), not a file,
        # so tests without a config see "no config" instead of the real ~/.config.
        clean["MIZINK_CONFIG"] = ""
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _set_config(self, text: str) -> str:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                          encoding="utf-8")
        tmp.write(text)
        tmp.close()
        os.environ["MIZINK_CONFIG"] = tmp.name
        self.addCleanup(os.unlink, tmp.name)
        return tmp.name

    def test_address_precedence_cli_env_file(self):
        self._set_config(json.dumps({"address": "AA:BB:CC:DD:EE:FF", "token": TEST_TOKEN}))
        os.environ["MIZINK_ADDRESS"] = "11:22:33:44:55:66"
        self.assertEqual(config.resolve_address("CC:CC:CC:CC:CC:CC"), "CC:CC:CC:CC:CC:CC")
        self.assertEqual(config.resolve_address(None), "11:22:33:44:55:66")
        del os.environ["MIZINK_ADDRESS"]
        self.assertEqual(config.resolve_address(None), "AA:BB:CC:DD:EE:FF")

    def test_missing_address_exits(self):
        with self.assertRaises(SystemExit):
            config.resolve_address(None)

    def test_malformed_config_treated_as_missing(self):
        self._set_config("{not json")
        with self.assertRaises(SystemExit):
            config.resolve_address(None)

    def test_bom_config_treated_as_missing(self):
        self._set_config("\ufeff" + json.dumps({"address": "AA:BB:CC:DD:EE:FF"}))
        with self.assertRaises(SystemExit):
            config.resolve_address(None)

    def test_list_config_does_not_crash(self):
        self._set_config("[]")
        with self.assertRaises(SystemExit):
            config.resolve_address(None)

    def test_token_precedence_cli_over_file(self):
        self._set_config(json.dumps({"token": "FF" * 12}))
        cipher = config.resolve_cipher(TEST_TOKEN)
        expected = Cipher.from_token(TEST_TOKEN).crypt(b"\x00" * 8)
        self.assertEqual(cipher.crypt(b"\x00" * 8), expected)

    def test_valid_token_resolves(self):
        self.assertIsInstance(config.resolve_cipher(TEST_TOKEN), Cipher)

    def test_invalid_token_exits(self):
        with self.assertRaises(SystemExit) as ctx:
            config.resolve_cipher("nothex")
        self.assertIn("invalid token", str(ctx.exception))

    def test_keystream_missing_exits(self):
        with self.assertRaises(SystemExit) as ctx:
            config.resolve_cipher(None, "no_such_file.ks")
        self.assertIn("keystream file not found", str(ctx.exception))

    def test_keystream_too_short_exits(self):
        with tempfile.NamedTemporaryFile("wb", delete=False) as tmp:
            tmp.write(b"\x00" * 100)
            path = tmp.name
        self.addCleanup(os.unlink, path)
        with self.assertRaises(SystemExit) as ctx:
            config.resolve_cipher(None, path)
        self.assertIn("too short", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
