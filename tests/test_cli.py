"""Small CLI helpers and clean-error-path tests that do not need a printer."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from mizink import transport_serial as ts
from mizink.cli import _battery_pct, main


class BatteryTests(unittest.TestCase):
    def test_prefers_battery_pct(self):
        # Firmware 1.1.4_0106 returns battery=3 (a status code) and battery_pct=87.
        self.assertEqual(_battery_pct({"battery": 3, "battery_pct": 87}), 87)

    def test_falls_back_to_battery(self):
        self.assertEqual(_battery_pct({"battery": 55}), 55)


class CliErrorPathTests(unittest.TestCase):
    """F-06: expected operational failures must become clean one-line errors.

    Isolate the config and env so these tests never read the real printer config.
    """

    def setUp(self):
        # Drop every MIZINK_* var and point the config at a path that does not exist.
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("MIZINK_")}
        self._env_patcher = mock.patch.dict(os.environ, clean_env, clear=True)
        self._env_patcher.start()
        self.addCleanup(self._env_patcher.stop)
        self._cfg_patcher = mock.patch(
            "mizink.config._config_path",
            return_value=Path("__no_such_mizink_config__.json"),
        )
        self._cfg_patcher.start()
        self.addCleanup(self._cfg_patcher.stop)

    def _exit(self, *argv) -> SystemExit:
        with self.assertRaises(SystemExit) as ctx:
            main(list(argv))
        return ctx.exception

    def test_invalid_token_exits_cleanly(self):
        err = self._exit("status", "--address", "AA:BB:CC:DD:EE:FF",
                         "--token", "nothex")
        self.assertIn("invalid token", str(err))

    def test_short_token_exits_cleanly(self):
        err = self._exit("status", "--address", "AA:BB:CC:DD:EE:FF",
                         "--token", "00" * 11)
        self.assertIn("invalid token", str(err))

    def test_missing_keystream_exits_cleanly(self):
        err = self._exit("status", "--address", "AA:BB:CC:DD:EE:FF",
                         "--keystream", "no_such_file.ks")
        self.assertIn("keystream file not found", str(err))

    def test_missing_image_exits_before_connecting(self):
        err = self._exit("print", "--address", "AA:BB:CC:DD:EE:FF",
                         "--token", "00" * 12, "no_such_image.jpg")
        self.assertIn("image not found", str(err))

    def test_open_failure_becomes_clean_error(self):
        with mock.patch.object(ts.serial, "Serial",
                               side_effect=ts.serial.SerialException("access denied")):
            err = self._exit("status", "--address", "AA:BB:CC:DD:EE:FF",
                             "--token", "00" * 12, "--port", "COM_NOPE")
        message = str(err)
        self.assertIn("error:", message)
        self.assertIn("COM_NOPE", message)
        self.assertNotIn("Traceback", message)


if __name__ == "__main__":
    unittest.main()
