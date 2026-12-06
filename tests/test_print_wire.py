"""Wire-level print lifecycle test: a fake printer that speaks the full protocol.

This exercises the real framing, RC4, rpc, print_job -> file frames -> confirm_job
-> job_info path end to end, without hardware. (F-09)
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

try:
    from mizink import transport_serial as ts
except ImportError:  # macOS without the `test` extra (pyserial) (F-10)
    ts = None

from mizink.crypto import Cipher
from mizink.printer import Printer, PrinterError
from mizink.protocol import (
    CH_FILE, CH_JSON, ENC_JSON, ENCTYPE_MIJIA, RESPONSE, build_frame, parse_frames,
)

TEST_TOKEN = "00112233445566778899aabb"


class ScriptedPrinterSerial:
    """Answers mixed_status / print_job / confirm_job / job_info over the wire."""

    instances: list["ScriptedPrinterSerial"] = []

    def __init__(self, port, baudrate=9600, timeout=None, write_timeout=None, **kwargs):
        self.port = port
        self.is_open = True
        self.writes: list[bytes] = []
        self._rx = bytearray()
        self._buf = bytearray()
        self.cipher = Cipher.from_token(TEST_TOKEN)
        self.job_id = 7
        self.job_state = "finished"
        self.prt_copies = 1
        self.status_result = {"category": "processing", "sub_category": "printing",
                              "error": 0, "battery_pct": 87}
        self.seen_methods: list[str] = []
        self.file_frames = 0
        ScriptedPrinterSerial.instances.append(self)

    @property
    def in_waiting(self):
        return len(self._rx)

    def read(self, size=1):
        data = bytes(self._rx[:size])
        del self._rx[:size]
        return data

    def write(self, data):
        self.writes.append(bytes(data))
        self._buf.extend(data)
        frames, left = parse_frames(bytes(self._buf))
        self._buf = bytearray(left)  # leftover is bytes; keep _buf a bytearray
        for frame in frames:
            self._handle(frame)
        return len(data)

    def feed(self, data):
        self._rx.extend(data)

    def close(self):
        self.is_open = False

    def _reply(self, frame, request, result):
        payload = json.dumps({"id": request["id"], "result": result},
                             separators=(",", ":")).encode()
        self.feed(build_frame(CH_JSON, RESPONSE, ENC_JSON, frame.msg_sn,
                              self.cipher.crypt(payload), ENCTYPE_MIJIA))

    def _handle(self, frame):
        assert frame.checksum_ok, "checksum mismatch"
        if frame.channel == CH_FILE:
            self.file_frames += 1
            return  # file frames get no reply
        assert frame.channel == CH_JSON, f"unexpected channel {frame.channel}"
        request = json.loads(self.cipher.crypt(frame.body))
        method = request.get("method")
        self.seen_methods.append(method)
        if method == "mixed_status":
            self._reply(frame, request, self.status_result)
        elif method == "print_job":
            self._reply(frame, request, {"job_id": self.job_id})
        elif method == "confirm_job":
            self._reply(frame, request, ["OK"])
        elif method == "job_info":
            self._reply(frame, request, [{"job_state": self.job_state,
                                          "prt_copies": self.prt_copies,
                                          "print_time": 50000}])
        elif method == "clean_data":
            pass  # fire-and-forget, no reply
        else:
            raise AssertionError(f"unexpected method {method!r}")


@unittest.skipUnless(ts is not None, "requires pyserial (pip install -e .[test])")
class WireLifecycleTests(unittest.TestCase):
    def setUp(self):
        ScriptedPrinterSerial.instances.clear()

    def test_print_image_lifecycle_over_wire(self):
        with mock.patch.object(ts.serial, "Serial", ScriptedPrinterSerial):
            printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN),
                              port="COM_TEST")
            with mock.patch("mizink.printer._image.prepare",
                            return_value=b"\xff\xd8\xff\xd9"):
                with printer:
                    outcome = printer.print_image("photo.jpg", timeout=10.0)

        self.assertTrue(outcome.finished)
        self.assertEqual(outcome.job_id, 7)

        fake = ScriptedPrinterSerial.instances[-1]
        # The lifecycle ran in order: print_job -> confirm_job -> job_info.
        seq = [m for m in fake.seen_methods if m in ("print_job", "confirm_job", "job_info")]
        self.assertEqual(seq, ["print_job", "confirm_job", "job_info"])
        self.assertGreaterEqual(fake.file_frames, 1)
        self.assertTrue(fake.writes and fake.writes[0].startswith(b"\x7e"))

    def test_mid_print_error_carries_partial_copies(self):
        """A job that errors after printing 2 of 3 copies reports prt_copies=2.

        The GUI uses that count to correct the paper counter (F-08), so the
        raised PrinterError must carry the partial outcome.
        """
        with mock.patch.object(ts.serial, "Serial", ScriptedPrinterSerial):
            printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN),
                              port="COM_TEST")
            with mock.patch("mizink.printer._image.prepare",
                            return_value=b"\xff\xd8\xff\xd9"):
                with printer:
                    fake = ScriptedPrinterSerial.instances[-1]
                    fake.job_state = "processing"
                    fake.prt_copies = 2
                    fake.status_result = {
                        "category": "error", "sub_category": "load_paper",
                        "error": -7101, "battery_pct": 87,
                    }
                    with self.assertRaises(PrinterError) as ctx:
                        printer.print_image("photo.jpg", timeout=10.0)

        self.assertEqual(ctx.exception.outcome.prt_copies, 2)


if __name__ == "__main__":
    unittest.main()
