"""Small CLI helpers and clean-error-path tests that do not need a printer."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mizink.cli import _battery_display, _battery_pct, main
from mizink.printer import PrinterError


class BatteryTests(unittest.TestCase):
    def test_prefers_battery_pct(self):
        # Firmware 1.1.4_0106 returns battery=3 (a status code) and battery_pct=87.
        self.assertEqual(_battery_pct({"battery": 3, "battery_pct": 87}), 87)

    def test_missing_battery_pct_returns_none(self):
        # `battery` is a status code on this firmware, never a percentage (F-21).
        self.assertIsNone(_battery_pct({"battery": 55}))

    def test_display_shows_percent_or_unknown(self):
        self.assertEqual(_battery_display({"battery_pct": 87}), "87%")
        self.assertEqual(_battery_display({"battery": 3}), "unknown")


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

    def test_copies_out_of_range_exits_cleanly(self):
        for bad in ("0", "-1", "10"):
            with mock.patch("mizink.cli._open") as fake_open:
                err = self._exit("print", "--address", "AA:BB:CC:DD:EE:FF",
                                 "--token", "00" * 12, "--copies", bad, "img.jpg")
            self.assertIn("copies", str(err))
            fake_open.assert_not_called()

    def test_open_failure_becomes_clean_error(self):
        try:
            from mizink import transport_serial as ts
        except ImportError:  # macOS without pyserial (F-10)
            self.skipTest("requires pyserial")
        with mock.patch.object(ts.serial, "Serial",
                               side_effect=ts.serial.SerialException("access denied")):
            err = self._exit("status", "--address", "AA:BB:CC:DD:EE:FF",
                             "--token", "00" * 12, "--port", "COM_NOPE")
        message = str(err)
        self.assertIn("error:", message)
        self.assertIn("COM_NOPE", message)
        self.assertNotIn("Traceback", message)


class _FakeConn:
    def __init__(self, is_open=True):
        self.is_open = is_open

    def pump(self, seconds):
        pass


class _FakePrinter:
    """Minimal Printer stand-in for the keepalive loop (no real connection)."""

    def __init__(self, address="AA:BB:CC:DD:EE:FF", fail_first_rpc=False,
                 interrupt_after=None):
        self.address = address
        self.conn = _FakeConn()
        self.fail_first_rpc = fail_first_rpc
        self.interrupt_after = interrupt_after
        self.rpc_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def rpc(self, method, params):
        self.rpc_calls += 1
        if self.fail_first_rpc and self.rpc_calls == 1:
            raise PrinterError("link lost waiting for reply to 'retime'")
        if self.interrupt_after is not None and self.rpc_calls >= self.interrupt_after:
            raise KeyboardInterrupt
        return {"result": None}

    def status(self):
        return {"category": "idle", "battery_pct": 87}


class KeepaliveTests(unittest.TestCase):
    """F-03: keepalive reconnect is an explicit policy, never an implicit one."""

    def test_interval_zero_exits_cleanly(self):
        with mock.patch("mizink.cli._open") as fake_open:
            with self.assertRaises(SystemExit) as ctx:
                main(["keepalive", "--address", "AA:BB:CC:DD:EE:FF",
                      "--token", "00" * 12, "--interval", "0"])
        self.assertIn("interval", str(ctx.exception))
        fake_open.assert_not_called()

    def test_drop_without_reconnect_exits_cleanly(self):
        with mock.patch("mizink.cli._open",
                        return_value=_FakePrinter(fail_first_rpc=True)):
            with self.assertRaises(SystemExit) as ctx:
                main(["keepalive", "--address", "AA:BB:CC:DD:EE:FF",
                      "--token", "00" * 12, "--interval", "1"])
        msg = str(ctx.exception)
        self.assertIn("link dropped", msg)
        self.assertIn("--reconnect", msg)
        self.assertNotIn("Traceback", msg)

    def test_with_reconnect_reopens_after_drop(self):
        opens = []

        def fake_open(a):
            opens.append(1)
            if len(opens) == 1:
                return _FakePrinter(fail_first_rpc=True)
            return _FakePrinter(interrupt_after=1)

        with mock.patch("mizink.cli._open", side_effect=fake_open), \
             mock.patch("mizink.cli.time.sleep", return_value=None):
            main(["keepalive", "--address", "AA:BB:CC:DD:EE:FF",
                  "--token", "00" * 12, "--interval", "1", "--reconnect"])
        self.assertEqual(len(opens), 2)

    def test_pause_file_blocks_open(self):
        with tempfile.TemporaryDirectory() as d:
            pause = Path(d) / "pause"
            pause.touch()
            with mock.patch("mizink.cli._open") as fake_open, \
                 mock.patch("mizink.cli.time.sleep", side_effect=KeyboardInterrupt):
                # Ctrl+C while waiting on the pause file: the loop must not have
                # opened the COM port yet.
                with self.assertRaises(SystemExit):
                    main(["keepalive", "--address", "AA:BB:CC:DD:EE:FF",
                          "--token", "00" * 12, "--pause-file", str(pause)])
            fake_open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
