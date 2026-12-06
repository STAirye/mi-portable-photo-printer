"""Hardware-free tests for the serial transport and the Printer plumbing.

The fake serial port records what the transport writes and can play back bytes. The
fake printer decrypts those frames with a throwaway token and answers `mixed_status`,
so framing + RC4 + `Printer.rpc` are exercised without a real device.
"""

from __future__ import annotations

import json
import time
import unittest
from unittest import mock

try:
    import serial
    from mizink import transport_serial as ts
except ImportError:  # macOS without the `test` extra (pyserial) (F-10)
    serial = None
    ts = None

from mizink.crypto import Cipher
from mizink.printer import Printer
from mizink.protocol import (
    CH_JSON, ENC_JSON, ENCTYPE_MIJIA, REQUEST, RESPONSE, build_frame, parse_frames,
)

TEST_TOKEN = "00112233445566778899aabb"

_SKIP = unittest.skipUnless(serial is not None, "requires pyserial (pip install -e .[test])")


class FakePort:
    def __init__(self, device, description, hwid):
        self.device = device
        self.description = description
        self.hwid = hwid


class FakeSerial:
    """Minimal pyserial stand-in: records writes, serves an RX buffer."""

    instances: list["FakeSerial"] = []

    def __init__(self, port, baudrate=9600, timeout=None, write_timeout=None, **kwargs):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.is_open = True
        self.writes: list[bytes] = []
        self._rx = bytearray()
        self.on_write = None
        FakeSerial.instances.append(self)

    @property
    def in_waiting(self) -> int:
        return len(self._rx)

    def read(self, size: int = 1) -> bytes:
        data = bytes(self._rx[:size])
        del self._rx[:size]
        return data

    def write(self, data: bytes) -> int:
        data = bytes(data)
        self.writes.append(data)
        if self.on_write is not None:
            self.on_write(data)
        return len(data)

    def feed(self, data: bytes) -> None:
        self._rx.extend(data)

    def close(self) -> None:
        self.is_open = False


class FakePrinterSerial(FakeSerial):
    """A fake printer that answers encrypted `mixed_status` requests."""

    instances: list["FakePrinterSerial"] = []
    status_result = {
        "category": "idle",
        "sub_category": "idle",
        "error": None,
        "battery": 87,
        "time_left": 600000,
    }

    def __init__(self, port, baudrate=9600, timeout=None, write_timeout=None, **kwargs):
        super().__init__(port, baudrate, timeout, write_timeout, **kwargs)
        self.cipher = Cipher.from_token(TEST_TOKEN)
        self._buf = bytearray()
        FakePrinterSerial.instances.append(self)

    def write(self, data: bytes) -> int:
        data = bytes(data)
        self.writes.append(data)
        self._buf.extend(data)
        frames, self._buf = parse_frames(bytes(self._buf))
        for frame in frames:
            self._handle(frame)
        return len(data)

    def _handle(self, frame) -> None:
        # F-09: assert the full frame (checksum, headers, enctype, packages),
        # not just the channel/method, so a build_frame regression in any field
        # fails the test instead of being silently accepted.
        assert frame.channel == CH_JSON, f"unexpected channel {frame.channel}"
        assert frame.interactive == REQUEST, f"unexpected interactive {frame.interactive}"
        assert frame.encoding == ENC_JSON, f"unexpected encoding {frame.encoding}"
        assert frame.enctype == ENCTYPE_MIJIA, f"unexpected enctype {frame.enctype}"
        assert frame.pkg_total == 1, f"unexpected pkg_total {frame.pkg_total}"
        assert frame.pkg_num == 1, f"unexpected pkg_num {frame.pkg_num}"
        assert frame.checksum_ok, "frame checksum mismatch"
        request = json.loads(self.cipher.crypt(frame.body))
        if request.get("method") != "mixed_status":
            raise AssertionError(f"unexpected method {request.get('method')!r}")
        payload = json.dumps(
            {"id": request["id"], "result": self.status_result},
            separators=(",", ":"),
        ).encode()
        response = build_frame(CH_JSON, RESPONSE, ENC_JSON, frame.msg_sn,
                               self.cipher.crypt(payload), ENCTYPE_MIJIA)
        self.feed(response)


class ShortWriteSerial(FakeSerial):
    def write(self, data: bytes) -> int:
        self.writes.append(bytes(data))
        return max(0, len(data) - 1)


class FloodingSerial(FakeSerial):
    """A port that always has data, but stops flooding after a short wall-clock time."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._flood_until = time.monotonic() + 0.4

    @property
    def in_waiting(self) -> int:
        return 1 if time.monotonic() < self._flood_until else 0

    def read(self, size: int = 1) -> bytes:
        return b"x" * size


@_SKIP
class PortDiscoveryTests(unittest.TestCase):
    def test_matches_mac_in_bth_enum_hwid(self):
        ports = [
            FakePort("COM1", "Puerto de comunicaciones (COM1)", r"ACPI\PNP0501\0"),
            FakePort(
                "COM3",
                "Serie estandar sobre el vinculo Bluetooth (COM3)",
                r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&005D"
                r"\8&189748F9&0&AABBCCDDEEFF_C00000000",
            ),
            FakePort(
                "COM4",
                "Serie estandar sobre el vinculo Bluetooth (COM4)",
                r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000"
                r"\8&189748F9&0&000000000000_00000002",
            ),
        ]
        with mock.patch.object(ts._list_ports, "comports", return_value=ports):
            self.assertEqual(ts.find_spp_port("AA:BB:CC:DD:EE:FF"), "COM3")

    def test_ignores_non_bluetooth_ports(self):
        ports = [FakePort("COM1", "Puerto de comunicaciones (COM1)", r"ACPI\PNP0501\0")]
        with mock.patch.object(ts._list_ports, "comports", return_value=ports):
            with self.assertRaises(ConnectionError) as ctx:
                ts.find_spp_port("AA:BB:CC:DD:EE:FF")
        message = str(ctx.exception)
        self.assertIn("AA:BB:CC:DD:EE:FF", message)
        self.assertIn("bthprops.cpl", message)
        self.assertIn("--port", message)

    def test_no_match_lists_other_spp_ports(self):
        ports = [
            FakePort(
                "COM4",
                "Serie estandar sobre el vinculo Bluetooth (COM4)",
                r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0000"
                r"\8&189748F9&0&000000000000_00000002",
            )
        ]
        with mock.patch.object(ts._list_ports, "comports", return_value=ports):
            with self.assertRaises(ConnectionError) as ctx:
                ts.find_spp_port("AA:BB:CC:DD:EE:FF")
        self.assertIn("COM4", str(ctx.exception))


@_SKIP
class ConnectionTests(unittest.TestCase):
    def setUp(self):
        FakeSerial.instances.clear()
        patcher = mock.patch.object(ts.serial, "Serial", FakeSerial)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_open_write_read_pump_close(self):
        conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
        conn.open()
        self.assertTrue(conn.is_open)
        fake = FakeSerial.instances[-1]
        self.assertEqual(fake.port, "COM_TEST")
        self.assertEqual(fake.baudrate, ts.DEFAULT_BAUD)
        self.assertEqual(fake.timeout, ts.READ_TIMEOUT)

        conn.write(b"\x7ehello\x7e")
        self.assertEqual(fake.writes, [b"\x7ehello\x7e"])
        fake.feed(b"abc")
        self.assertEqual(conn.read_available(), b"abc")
        self.assertEqual(conn.read_available(), b"")

        fake.feed(b"def")
        conn.pump(0.05)
        self.assertEqual(conn.read_available(), b"def")

        conn.close()
        self.assertFalse(conn.is_open)
        self.assertFalse(fake.is_open)

    def test_write_before_open_raises(self):
        conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
        with self.assertRaises(ConnectionError):
            conn.write(b"x")

    def test_write_failure_marks_link_lost(self):
        conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
        conn.open()
        fake = FakeSerial.instances[-1]

        def fail(_data):
            raise serial.SerialException("link gone")

        fake.on_write = fail
        with self.assertRaises(ConnectionError):
            conn.write(b"x")
        self.assertFalse(conn.is_open)

    def test_short_write_marks_link_lost(self):
        with mock.patch.object(ts.serial, "Serial", ShortWriteSerial):
            conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
            conn.open()
            with self.assertRaises(ConnectionError):
                conn.write(b"abcdef")
        self.assertFalse(conn.is_open)

    def test_open_failure_is_actionable(self):
        with mock.patch.object(ts.serial, "Serial",
                               side_effect=serial.SerialException("access denied")):
            conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
            with self.assertRaises(ConnectionError) as ctx:
                conn.open()
        message = str(ctx.exception)
        self.assertIn("COM_TEST", message)
        self.assertIn("Close other apps", message)

    def test_pump_respects_deadline_under_continuous_data(self):
        # F-04: a stream that never stops delivering must not make pump() overrun
        # its deadline. The fix returns at ~0.05 s; without it, pump() keeps
        # draining until the fake stops flooding (~0.4 s).
        with mock.patch.object(ts.serial, "Serial", FloodingSerial):
            conn = ts.Connection("AA:BB:CC:DD:EE:FF", port="COM_TEST")
            conn.open()
            start = time.monotonic()
            conn.pump(0.05)
            elapsed = time.monotonic() - start
        self.assertLess(elapsed, 0.25)

    def test_open_retries_discovery_until_port_appears(self):
        # F-17: the printer's COM port can appear a moment after pairing; open()
        # must retry discovery instead of failing on the first miss.
        calls = []

        def discover(address):
            calls.append(address)
            if len(calls) < 3:
                raise ConnectionError("no port yet")
            return "COM_TEST"

        with mock.patch.object(ts, "find_spp_port", side_effect=discover), \
             mock.patch.object(ts.time, "sleep", return_value=None):
            conn = ts.Connection("AA:BB:CC:DD:EE:FF")
            conn.open(timeout=5.0)
        self.assertTrue(conn.is_open)
        self.assertEqual(len(calls), 3)

    def test_open_raises_after_discovery_deadline(self):
        clock = [0.0]
        with mock.patch.object(ts, "find_spp_port",
                               side_effect=ConnectionError("no port yet")), \
             mock.patch.object(ts.time, "sleep",
                               side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
             mock.patch.object(ts.time, "monotonic", side_effect=lambda: clock[0]):
            conn = ts.Connection("AA:BB:CC:DD:EE:FF")
            with self.assertRaises(ConnectionError):
                conn.open(timeout=1.0)


@_SKIP
class FakePrinterTests(unittest.TestCase):
    def test_status_over_fake_serial(self):
        with mock.patch.object(ts.serial, "Serial", FakePrinterSerial):
            printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN),
                              port="COM_TEST")
            with printer:
                status = printer.status()
        self.assertEqual(status["battery"], 87)
        self.assertEqual(status["category"], "idle")
        fake = FakePrinterSerial.instances[-1]
        self.assertEqual(fake.port, "COM_TEST")
        self.assertTrue(fake.writes)
        self.assertTrue(fake.writes[0].startswith(b"\x7e"))


if __name__ == "__main__":
    unittest.main()
