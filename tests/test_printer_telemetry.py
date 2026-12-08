"""Printer telemetry: event.big_data parsing, polling and PrintOutcome (no hardware)."""

from __future__ import annotations

import unittest
from unittest import mock

from mizink.crypto import Cipher
from mizink.printer import Printer, PrinterError, PrintOutcome

TEST_TOKEN = "00112233445566778899aabb"


class FakeConn:
    def __init__(self):
        self.is_open = True

    def pump(self, seconds=0.0):
        pass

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


BIG_DATA = {
    "method": "event.big_data",
    "params": {
        "total": {"printed": 42, "finished": 40},
        "TMD_code": "TMD",
        "did": "did-1",
    },
}


class ParseTelemetryTests(unittest.TestCase):
    def test_flattens_the_counters(self):
        self.assertEqual(Printer._parse_telemetry(BIG_DATA["params"]), {
            "printed_total": 42,
            "finished_total": 40,
            "tmd_code": "TMD",
            "did": "did-1",
        })

    def test_missing_total_is_none(self):
        self.assertEqual(Printer._parse_telemetry({})["printed_total"], None)
        self.assertEqual(Printer._parse_telemetry({})["finished_total"], None)

    def test_non_dict_params_is_empty(self):
        expected = {
            "printed_total": None,
            "finished_total": None,
            "tmd_code": None,
            "did": None,
        }
        self.assertEqual(Printer._parse_telemetry(None), expected)
        self.assertEqual(Printer._parse_telemetry("nope"), expected)

    def test_non_dict_total_is_empty(self):
        self.assertEqual(Printer._parse_telemetry({"total": []})["printed_total"],
                         None)


class IngestTests(unittest.TestCase):
    def test_big_data_updates_last_telemetry(self):
        printer = make_printer()
        printer._ingest_event(BIG_DATA)
        self.assertEqual(printer.last_telemetry["printed_total"], 42)

    def test_other_events_are_ignored(self):
        printer = make_printer()
        printer.last_telemetry = {"printed_total": 5}
        printer._ingest_event({"method": "event.something"})
        self.assertEqual(printer.last_telemetry, {"printed_total": 5})

    def test_non_dict_event_is_ignored(self):
        printer = make_printer()
        printer._ingest_event("nope")
        self.assertEqual(printer.last_telemetry, {})


class PollTelemetryTests(unittest.TestCase):
    def test_poll_drains_and_ingests_big_data(self):
        printer = make_printer()
        printer.events = lambda: [BIG_DATA, {"method": "event.other"}]
        result = printer.poll_telemetry()
        self.assertEqual(result["printed_total"], 42)
        self.assertEqual(printer.last_telemetry["printed_total"], 42)

    def test_poll_returns_a_copy(self):
        printer = make_printer()
        printer.events = lambda: [BIG_DATA]
        result = printer.poll_telemetry()
        result["printed_total"] = 0
        self.assertEqual(printer.last_telemetry["printed_total"], 42)

    def test_poll_without_events_is_empty(self):
        printer = make_printer()
        self.assertEqual(printer.poll_telemetry(), {})


class BestEffortTests(unittest.TestCase):
    def test_link_error_keeps_the_last_reading(self):
        printer = make_printer()
        printer.last_telemetry = {"printed_total": 5}

        def boom():
            raise OSError("link lost")

        printer.events = boom
        self.assertEqual(printer._poll_telemetry_best_effort(),
                         {"printed_total": 5})

    def test_link_error_is_not_swallowed_as_empty(self):
        # The fallback must be the last known counters, not an empty dict.
        printer = make_printer()
        printer.last_telemetry = {"printed_total": 7, "finished_total": 6}

        def boom():
            raise OSError("link lost")

        printer.events = boom
        result = printer._poll_telemetry_best_effort()
        self.assertEqual(result, {"printed_total": 7, "finished_total": 6})


class OutcomeTests(unittest.TestCase):
    def _run(self, printer, **kwargs):
        with mock.patch("mizink.printer._image.prepare", return_value=b"JPEG"):
            return printer.print_image("photo.jpg", **kwargs)

    def test_finished_outcome_carries_a_trailing_event(self):
        printer = make_printer()
        calls = iter([[], [BIG_DATA]])
        printer.events = lambda: next(calls)
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "finished", "prt_copies": 1}
        outcome = self._run(printer, timeout=1.0)
        self.assertTrue(outcome.finished)
        self.assertEqual(outcome.telemetry["printed_total"], 42)

    def test_timeout_outcome_carries_the_counter(self):
        printer = make_printer()
        printer.events = lambda: [BIG_DATA]
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "printing"}
        outcome = self._run(printer, timeout=0.05)
        self.assertTrue(outcome.timed_out)
        self.assertEqual(outcome.telemetry["printed_total"], 42)

    def test_error_outcome_carries_the_counter(self):
        printer = make_printer()
        calls = iter([[BIG_DATA], []])
        printer.events = lambda: next(calls)
        printer.status = lambda: {"category": "error", "sub_category": "load_paper",
                                  "error": -7101}
        printer.job_info = lambda job_id: {"job_state": "printing", "prt_copies": 2}
        with self.assertRaises(PrinterError) as ctx:
            self._run(printer, timeout=1.0)
        self.assertEqual(ctx.exception.outcome.prt_copies, 2)
        self.assertEqual(ctx.exception.outcome.telemetry["printed_total"], 42)

    def test_no_wait_does_not_poll(self):
        printer = make_printer()

        def boom():
            raise AssertionError("polled before the job finished")

        printer.events = boom
        outcome = self._run(printer, wait=False)
        self.assertEqual(outcome.telemetry, {})

    def test_link_error_after_finished_keeps_the_last_counter(self):
        printer = make_printer()
        calls = iter([[BIG_DATA]])

        def events():
            try:
                return next(calls)
            except StopIteration:
                raise OSError("link lost") from None

        printer.events = events
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "finished"}
        outcome = self._run(printer, timeout=1.0)
        self.assertTrue(outcome.finished)
        self.assertEqual(outcome.telemetry["printed_total"], 42)

    def test_on_status_sees_the_event(self):
        printer = make_printer()
        calls = iter([[BIG_DATA], []])
        printer.events = lambda: next(calls)
        printer.status = lambda: {"category": "processing", "sub_category": "printing",
                                  "error": 0}
        printer.job_info = lambda job_id: {"job_state": "finished"}
        seen = []
        self._run(printer, timeout=1.0, on_status=seen.append)
        self.assertEqual(seen[0], {"event": BIG_DATA})

    def test_outcome_telemetry_defaults_are_independent(self):
        first = PrintOutcome(job_id=1)
        second = PrintOutcome(job_id=2)
        first.telemetry["printed_total"] = 1
        self.assertEqual(second.telemetry, {})


if __name__ == "__main__":
    unittest.main()
