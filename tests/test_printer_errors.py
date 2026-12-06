"""Printer error handling that does not need hardware."""

from __future__ import annotations

import unittest
from unittest import mock

from mizink.crypto import Cipher
from mizink.printer import (
    Printer, PrinterError, RpcError, _check_status, _job_rejection_message,
    _rpc_result,
)

TEST_TOKEN = "00112233445566778899aabb"


class StatusErrorTests(unittest.TestCase):
    def test_no_error_passes(self):
        _check_status({"error": 0, "category": "printing", "sub_category": "printing"})

    def test_no_paper_raises_with_code_and_hint(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -7103, "category": "processing",
                           "sub_category": "load_paper"})
        message = str(ctx.exception)
        self.assertIn("-7103", message)
        self.assertIn("paper", message)

    def test_load_paper_7101_raises_with_hint(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -7101, "category": "error",
                           "sub_category": "load_paper"})
        message = str(ctx.exception)
        self.assertIn("-7101", message)
        self.assertIn("paper", message)

    def test_unknown_error_still_raises(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -9999, "category": "processing",
                           "sub_category": "printing"})
        self.assertIn("-9999", str(ctx.exception))


class JobRejectionTests(unittest.TestCase):
    def test_not_ready_has_actionable_hint(self):
        message = _job_rejection_message(-8002)
        self.assertIn("-8002", message)
        self.assertIn("not ready", message)
        self.assertIn("paper", message)

    def test_unknown_print_job_code_is_kept(self):
        self.assertIn("-9999", _job_rejection_message(-9999))


class RpcResultTests(unittest.TestCase):
    def test_result_is_unwrapped(self):
        self.assertEqual(_rpc_result({"id": 1, "result": {"a": 1}}, "m"), {"a": 1})

    def test_error_reply_raises_rpc_error(self):
        with self.assertRaises(RpcError) as ctx:
            _rpc_result({"id": 1, "error": {"code": -1, "message": "bad"}}, "m")
        message = str(ctx.exception)
        self.assertIn("-1", message)
        self.assertIn("bad", message)

    def test_string_error_reply_raises(self):
        with self.assertRaises(RpcError) as ctx:
            _rpc_result({"id": 1, "error": "boom"}, "m")
        self.assertIn("boom", str(ctx.exception))

    def test_non_dict_reply_raises(self):
        with self.assertRaises(PrinterError):
            _rpc_result("not a dict", "m")


class RpcWrapperTests(unittest.TestCase):
    """status()/job_info()/device_info() must not swallow a JSON-RPC error reply."""

    def _printer(self, reply):
        printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN))
        printer.rpc = mock.Mock(return_value=reply)
        return printer

    def test_status_propagates_error(self):
        printer = self._printer({"id": 1, "error": {"code": -9999, "message": "x"}})
        with self.assertRaises(RpcError):
            printer.status()

    def test_job_info_propagates_error(self):
        printer = self._printer({"id": 1, "error": {"code": -1}})
        with self.assertRaises(RpcError):
            printer.job_info(1)

    def test_device_info_propagates_error(self):
        printer = self._printer({"id": 1, "error": {"code": -1}})
        with self.assertRaises(RpcError):
            printer.device_info()

    def test_status_returns_result(self):
        printer = self._printer({"id": 1, "result": {"battery_pct": 87}})
        self.assertEqual(printer.status()["battery_pct"], 87)

    def test_status_result_empty_dict_when_result_missing(self):
        # A reply with neither error nor result yields an empty status dict.
        printer = self._printer({"id": 1})
        self.assertEqual(printer.status(), {})


class RpcLinkLossTests(unittest.TestCase):
    """F-05: a dropped link must fail fast, not spin `rpc()` at 100 % CPU."""

    class _LinkLostConn:
        def __init__(self):
            self.is_open = True
            self.pump_calls = 0

        def write(self, frame):
            pass

        def pump(self, seconds):
            self.pump_calls += 1
            self.is_open = False  # a read error marks the link lost

        def read_available(self):
            return b""

    def test_rpc_raises_link_lost_instead_of_spinning(self):
        printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN))
        conn = self._LinkLostConn()
        printer.conn = conn
        with self.assertRaises(PrinterError) as ctx:
            printer.rpc("mixed_status", [], timeout=1.0)
        self.assertIn("link lost", str(ctx.exception))
        # One pump detects the loss; the next iteration raises. A hot loop would
        # call pump thousands of times before the 1 s timeout.
        self.assertEqual(conn.pump_calls, 1)


class _FakeConn:
    def __init__(self):
        self.is_open = True

    def pump(self, seconds=0.0):
        pass


class StartJobTests(unittest.TestCase):
    """F-09: `_start_job` retries busy (`-8006`) and rejects not-ready (`-8002`)."""

    def _printer(self):
        printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN))
        printer.conn = _FakeConn()
        return printer

    def test_retries_busy_then_accepts(self):
        printer = self._printer()
        calls = {"n": 0}

        def rpc(method, params, timeout=30):
            calls["n"] += 1
            if calls["n"] < 3:
                return {"id": 1, "error": {"code": -8006}}
            return {"id": 1, "result": {"job_id": 7}}

        printer.rpc = rpc
        self.assertEqual(printer._start_job(100, 1), 7)
        self.assertEqual(calls["n"], 3)

    def test_rejects_not_ready_8002(self):
        printer = self._printer()
        printer.rpc = lambda *a, **k: {"id": 1, "error": {"code": -8002}}
        with self.assertRaises(PrinterError) as ctx:
            printer._start_job(100, 1)
        self.assertIn("-8002", str(ctx.exception))
        self.assertIn("not ready", str(ctx.exception))

    def test_rejects_unknown_code(self):
        printer = self._printer()
        printer.rpc = lambda *a, **k: {"id": 1, "error": {"code": -9999}}
        with self.assertRaises(PrinterError) as ctx:
            printer._start_job(100, 1)
        self.assertIn("-9999", str(ctx.exception))


class DrainTests(unittest.TestCase):
    """F-16: `_drain` must drop a frame whose checksum fails, not accept it."""

    def _printer_with_frame(self, frame: bytes):
        class _Conn:
            def read_available(self):
                return frame

        printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN))
        printer.conn = _Conn()
        return printer

    def test_drain_drops_bad_checksum_frame(self):
        from mizink.protocol import build_frame, CH_JSON, REQUEST, ENC_JSON, ENCTYPE_MIJIA

        frame = bytearray(build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"payload",
                                      ENCTYPE_MIJIA))
        frame[20] ^= 0xFF  # corrupt the first body byte -> checksum mismatch
        printer = self._printer_with_frame(bytes(frame))
        printer._drain()
        self.assertEqual(printer._frames, [])

    def test_drain_accepts_good_frame(self):
        from mizink.protocol import build_frame, CH_JSON, REQUEST, ENC_JSON, ENCTYPE_MIJIA

        frame = build_frame(CH_JSON, REQUEST, ENC_JSON, 1, b"payload", ENCTYPE_MIJIA)
        printer = self._printer_with_frame(frame)
        printer._drain()
        self.assertEqual(len(printer._frames), 1)
        self.assertTrue(printer._frames[0].checksum_ok)


if __name__ == "__main__":
    unittest.main()
