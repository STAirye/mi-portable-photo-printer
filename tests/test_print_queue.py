"""PrintQueue: order, cancellation, outcomes and the worker events (no Tk)."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from pathlib import Path

from mizink.print_queue import PrintQueue
from mizink.printer import PrintOutcome, PrinterError


class FakePrinter:
    def __init__(self):
        self.closed = False
        self.status_calls = 0

    def status(self, timeout=15.0):
        self.status_calls += 1
        return {"category": "idle", "error": 0}


class FakeService:
    def __init__(self, outcomes=None, exc=None, on_print=None):
        self.outcomes = list(outcomes or [])
        self.exc = exc
        self.on_print = on_print
        self.connected = []
        self.print_calls = []
        self.printer = FakePrinter()

    @contextmanager
    def connect(self, cfg):
        self.connected.append(cfg)
        try:
            yield self.printer
        finally:
            self.printer.closed = True

    def print_one(self, printer, source, copies=1, fit="cover",
                  on_progress=None, on_status=None, timeout=0.0):
        self.print_calls.append({
            "printer": printer, "source": source, "copies": copies,
            "fit": fit, "timeout": timeout,
            "on_progress": on_progress, "on_status": on_status,
        })
        if self.exc is not None:
            raise self.exc
        outcome = self.outcomes.pop(0)
        if on_progress:
            on_progress(1, 2)
        if on_status:
            on_status({"category": "processing"})
        if self.on_print is not None:
            self.on_print(len(self.print_calls))
        return outcome


def run(queue, service, cfg=("AA", "cipher", "COM3")):
    events = []
    queue.run(service, cfg, events.append)
    return events


class StateTests(unittest.TestCase):
    def test_snapshot_and_progress(self):
        q = PrintQueue(["a.jpg", "b.jpg", "c.jpg"], copies=2, fit="cover")
        self.assertEqual((q.total, q.printed, q.pending), (3, 0, 3))
        self.assertEqual(q.next_photo(), Path("a.jpg"))
        self.assertEqual(q.photos, [Path("a.jpg"), Path("b.jpg"), Path("c.jpg")])
        self.assertEqual(q.copies, 2)
        self.assertEqual(q.fit, "cover")

        q.record(PrintOutcome(job_id=1, finished=True, prt_copies=2))
        self.assertEqual((q.printed, q.pending), (1, 2))
        self.assertEqual(q.next_photo(), Path("b.jpg"))
        self.assertEqual(q.remaining_photos(), [Path("b.jpg"), Path("c.jpg")])

        q.record(PrintOutcome(job_id=2, finished=True, prt_copies=1))
        q.record(PrintOutcome(job_id=3, finished=True, prt_copies=0))
        self.assertIsNone(q.next_photo())
        self.assertEqual(q.remaining_photos(), [])

    def test_copies_are_at_least_one(self):
        self.assertEqual(PrintQueue(["a"], copies=0).copies, 1)

    def test_defaults(self):
        q = PrintQueue(["a"])
        self.assertEqual(q.fit, "contain")
        self.assertEqual(q.copies, 1)
        self.assertEqual(q.last_sheets, 0)
        self.assertEqual(q.sheets_used, 0)

    def test_cancel_event(self):
        q = PrintQueue(["a"])
        self.assertFalse(q.cancelled)
        q.cancel()
        self.assertTrue(q.cancelled)

    def test_empty_queue_has_no_next_photo(self):
        q = PrintQueue([])
        self.assertIsNone(q.next_photo())
        self.assertEqual((q.total, q.printed, q.pending), (0, 0, 0))

    def test_pending_never_negative(self):
        q = PrintQueue(["a"])
        q.index = 5
        self.assertEqual(q.pending, 0)

    def test_record_uses_measured_copies_and_falls_back(self):
        q = PrintQueue(["a", "b"], copies=3)
        self.assertEqual(q.record(PrintOutcome(job_id=1, prt_copies=2)), 2)
        self.assertEqual(q.record(PrintOutcome(job_id=2, prt_copies=None)), 3)
        self.assertEqual(q.sheets_used, 5)
        self.assertEqual(q.last_sheets, 3)
        self.assertEqual([o.job_id for o in q.outcomes], [1, 2])

    def test_failure_sheets(self):
        exc = PrinterError("boom")
        self.assertEqual(PrintQueue.failure_sheets(exc, 3), 3)
        exc.outcome = PrintOutcome(job_id=1, prt_copies=2)
        self.assertEqual(PrintQueue.failure_sheets(exc, 3), 2)
        exc.outcome = PrintOutcome(job_id=1, prt_copies=0)
        self.assertEqual(PrintQueue.failure_sheets(exc, 3), 0)

    def test_printed_total_from_an_outcome(self):
        self.assertIsNone(PrintQueue.printed_total(None))
        self.assertIsNone(PrintQueue.printed_total(object()))
        self.assertIsNone(PrintQueue.printed_total(PrintOutcome(job_id=1)))
        self.assertIsNone(PrintQueue.printed_total(
            PrintOutcome(job_id=1, telemetry={"finished_total": 5})))
        self.assertIsNone(PrintQueue.printed_total(
            PrintOutcome(job_id=1, telemetry=["not", "a", "dict"])))
        self.assertEqual(PrintQueue.printed_total(
            PrintOutcome(job_id=1, telemetry={"printed_total": 42})), 42)
        self.assertEqual(PrintQueue.printed_total(
            PrintOutcome(job_id=1, telemetry={"printed_total": 0})), 0)

    def test_failure_printed_total(self):
        exc = PrinterError("boom")
        self.assertIsNone(PrintQueue.failure_printed_total(exc))
        exc.outcome = PrintOutcome(job_id=1, telemetry={"printed_total": 9})
        self.assertEqual(PrintQueue.failure_printed_total(exc), 9)


class RunTests(unittest.TestCase):
    def test_success_events_and_calls(self):
        outcomes = [
            PrintOutcome(job_id=11, finished=True, prt_copies=2,
                         telemetry={"printed_total": 50}),
            PrintOutcome(job_id=12, finished=True, prt_copies=1,
                         telemetry={"printed_total": 52}),
        ]
        service = FakeService(outcomes)
        q = PrintQueue(["a.jpg", "b.jpg"], copies=2, fit="stretch")

        events = run(q, service, cfg=("AA", "cipher", "COM3"))

        kinds = [kind for kind, _ in events]
        self.assertEqual(kinds, [
            "estado",
            "log", "prog", "evento", "hecho",
            "log", "prog", "evento", "hecho",
            "fin",
        ])
        self.assertEqual(events[-1], ("fin", [11, 12]))
        self.assertEqual(events[0], ("estado", {"category": "idle", "error": 0}))
        self.assertEqual(events[1], ("log", "[1/2] a.jpg"))
        self.assertEqual(events[2], ("prog", (1, 2)))
        self.assertEqual(events[3], ("evento", {"category": "processing"}))
        self.assertEqual(events[4], ("hecho", (1, 2, 2, 50)))
        self.assertEqual(events[8], ("hecho", (2, 2, 1, 52)))
        self.assertEqual(q.index, 2)
        self.assertEqual(q.sheets_used, 3)
        self.assertEqual(service.connected, [("AA", "cipher", "COM3")])
        self.assertTrue(service.printer.closed)
        self.assertEqual(service.printer.status_calls, 1)

        first = service.print_calls[0]
        self.assertEqual(first["copies"], 2)
        self.assertEqual(first["fit"], "stretch")
        self.assertEqual(first["timeout"], 120.0)
        self.assertEqual(first["source"], Path("a.jpg"))
        self.assertIs(first["printer"], service.printer)
        self.assertTrue(callable(first["on_progress"]))
        self.assertTrue(callable(first["on_status"]))

    def test_empty_queue_still_connects_and_finishes(self):
        service = FakeService()
        q = PrintQueue([])
        events = run(q, service)
        self.assertEqual([k for k, _ in events], ["estado", "fin"])
        self.assertEqual(events[-1], ("fin", []))
        self.assertEqual(service.print_calls, [])
        self.assertTrue(service.printer.closed)

    def test_cancel_before_first_photo(self):
        service = FakeService([PrintOutcome(job_id=1)])
        q = PrintQueue(["a.jpg"])
        q.cancel()
        events = run(q, service)
        self.assertEqual([k for k, _ in events], ["estado", "cancelado"])
        self.assertEqual(events[-1], ("cancelado", []))
        self.assertEqual(service.print_calls, [])
        self.assertEqual(q.index, 0)
        self.assertTrue(service.printer.closed)

    def test_cancel_after_current_photo_stops_the_queue(self):
        q = PrintQueue(["a.jpg", "b.jpg"])
        service = FakeService(
            [PrintOutcome(job_id=1, finished=True, prt_copies=1)],
            on_print=lambda n: q.cancel() if n == 1 else None,
        )
        events = run(q, service)
        kinds = [k for k, _ in events]
        self.assertEqual(kinds, ["estado", "log", "prog", "evento", "hecho",
                                 "cancelado"])
        self.assertEqual(events[-1], ("cancelado", [1]))
        self.assertEqual(len(service.print_calls), 1)
        self.assertEqual(q.index, 1)

    def test_cancel_during_last_photo_reports_cancelled(self):
        q = PrintQueue(["a.jpg"])
        service = FakeService(
            [PrintOutcome(job_id=1, finished=True, prt_copies=1)],
            on_print=lambda n: q.cancel(),
        )
        events = run(q, service)
        self.assertEqual([k for k, _ in events],
                         ["estado", "log", "prog", "evento", "hecho",
                          "cancelado"])
        self.assertEqual(events[-1], ("cancelado", [1]))

    def test_error_without_outcome_uses_requested_copies(self):
        exc = PrinterError("print_job rejected (error -8002)")
        service = FakeService(exc=exc)
        q = PrintQueue(["a.jpg", "b.jpg"], copies=2)
        events = run(q, service)
        self.assertEqual(events[-1][0], "err")
        err, sheets, printed_total = events[-1][1]
        self.assertIs(err, exc)
        self.assertEqual(sheets, 2)
        self.assertIsNone(printed_total)
        self.assertEqual(q.index, 0)
        self.assertTrue(service.printer.closed)

    def test_error_with_partial_outcome_uses_measured_sheets(self):
        exc = PrinterError("printer error -7101")
        exc.outcome = PrintOutcome(
            job_id=1, prt_copies=1, telemetry={"printed_total": 77})
        service = FakeService(exc=exc)
        q = PrintQueue(["a.jpg"], copies=3)
        events = run(q, service)
        self.assertEqual(events[-1], ("err", (exc, 1, 77)))

    def test_error_outcome_without_telemetry(self):
        exc = PrinterError("printer error -7101")
        exc.outcome = PrintOutcome(job_id=1, prt_copies=2)
        service = FakeService(exc=exc)
        events = run(PrintQueue(["a.jpg"], copies=3), service)
        self.assertEqual(events[-1], ("err", (exc, 2, None)))

    def test_status_failure_is_reported(self):
        class Broken(FakeService):
            @contextmanager
            def connect(self, cfg):
                raise PrinterError("link lost")
        q = PrintQueue(["a.jpg"])
        events = run(q, Broken())
        self.assertEqual(events[-1][0], "err")
        self.assertEqual(events[-1][1][1], 1)


if __name__ == "__main__":
    unittest.main()
