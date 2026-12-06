"""Print-lifecycle tests: `print_image` must not report a timed-out job as printed.

These cover F-01 from the 2026-12-06 audit: a print that never reports `finished`
used to be returned as a success (and the GUI decremented paper for it). No hardware
and no real serial port are needed; the Printer's connection and RPC layer are stubbed.
"""

from __future__ import annotations

import time
import unittest
from unittest import mock

from mizink.crypto import Cipher
from mizink.printer import Printer, PrinterError

TEST_TOKEN = "00112233445566778899aabb"


class FakeConn:
    """A connection that never produces data and never really sleeps."""

    def __init__(self):
        self.is_open = True

    def pump(self, seconds=0.0):
        time.sleep(0.001)

    def write(self, frame):
        pass

    def read_available(self):
        return b""


def make_printer() -> Printer:
    printer = Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token(TEST_TOKEN))
    printer.conn = FakeConn()
    printer.clean_data = lambda: None
    printer._start_job = lambda file_size, copies: 7
    printer._send_file = lambda job_id, data, on_progress=None: None
    printer.rpc = lambda method, *a, **k: {"result": ["OK"]}
    printer.events = lambda: []
    return printer


class PrintOutcomeTests(unittest.TestCase):
    def _run(self, printer, **kwargs):
        with mock.patch("mizink.printer._image.prepare", return_value=b"JPEG"):
            return printer.print_image("photo.jpg", **kwargs)

    def test_finished_returns_completed_outcome(self):
        printer = make_printer()
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "finished", "prt_copies": 2,
                                           "print_time": 50000}
        outcome = self._run(printer, timeout=1.0)
        self.assertTrue(outcome.finished)
        self.assertFalse(outcome.timed_out)
        self.assertTrue(outcome.completed)
        self.assertEqual(outcome.job_id, 7)
        self.assertEqual(outcome.job_state, "finished")
        self.assertEqual(outcome.prt_copies, 2)
        self.assertEqual(outcome.print_time, 50000)

    def test_stays_printing_times_out(self):
        printer = make_printer()
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "printing", "print_time": 0}
        outcome = self._run(printer, timeout=0.05)
        self.assertTrue(outcome.timed_out)
        self.assertFalse(outcome.completed)
        self.assertEqual(outcome.job_state, "printing")

    def test_idle_after_processing_completes(self):
        printer = make_printer()
        statuses = iter([
            {"category": "processing", "sub_category": "printing", "error": 0},
            {"category": "idle", "sub_category": "idle", "error": 0},
        ])
        printer.status = lambda: next(statuses)
        printer.job_info = lambda job_id: {"job_state": "printing"}
        outcome = self._run(printer, timeout=1.0)
        self.assertTrue(outcome.idle_after_processing)
        self.assertFalse(outcome.finished)
        self.assertFalse(outcome.timed_out)
        self.assertTrue(outcome.completed)

    def test_status_error_mid_wait_raises(self):
        printer = make_printer()
        printer.status = lambda: {"category": "error", "sub_category": "load_paper",
                                  "error": -7101}
        printer.job_info = lambda job_id: {"job_state": "printing"}
        with self.assertRaises(PrinterError):
            self._run(printer, timeout=1.0)

    def test_no_wait_returns_sent_outcome(self):
        printer = make_printer()
        outcome = self._run(printer, wait=False)
        self.assertEqual(outcome.job_id, 7)
        self.assertFalse(outcome.completed)
        self.assertFalse(outcome.timed_out)


if __name__ == "__main__":
    unittest.main()
