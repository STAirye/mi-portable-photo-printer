"""PrinterService: one port lease, connect, status, print one (no Tk)."""

from __future__ import annotations

import threading
import unittest

from mizink.printer import PrinterError, PrintOutcome
from mizink.printer_service import PortBusy, PrinterService


class TrackingLock:
    def __init__(self):
        self._lock = threading.Lock()
        self.acquires = []
        self.releases = 0

    def acquire(self, timeout=-1.0):
        result = self._lock.acquire(timeout=timeout)
        self.acquires.append((timeout, result))
        return result

    def release(self):
        self.releases += 1
        self._lock.release()

    def locked(self):
        return self._lock.locked()


class FakePrinter:
    def __init__(self, address, cipher, verbose=False, port=None):
        self.address = address
        self.cipher = cipher
        self.port = port
        self.entered = 0
        self.closed = 0
        self.status_calls = []
        self.print_calls = []
        self.rpc_calls = []
        self.outcome = PrintOutcome(job_id=7, finished=True, prt_copies=1)
        self.status_result = {"category": "idle", "error": 0}
        self.telemetry = {"printed_total": 12, "finished_total": 10}
        self.telemetry_calls = 0

    def __enter__(self):
        self.entered += 1
        return self

    def __exit__(self, *exc):
        self.closed += 1

    def status(self, timeout=15.0):
        self.status_calls.append(timeout)
        return self.status_result

    def poll_telemetry(self):
        self.telemetry_calls += 1
        return dict(self.telemetry)

    def rpc(self, method, params, timeout=15.0, expect_reply=True):
        self.rpc_calls.append((method, params, timeout))
        return {"result": ["OK"]}

    def print_image(self, source, copies=1, fit="cover", on_progress=None,
                    on_status=None, wait=True, timeout=180.0):
        self.print_calls.append({
            "source": source, "copies": copies, "fit": fit,
            "on_progress": on_progress, "on_status": on_status,
            "timeout": timeout, "wait": wait,
        })
        return self.outcome


class Factory:
    def __init__(self):
        self.created = []

    def __call__(self, address, cipher, verbose=False, port=None):
        printer = FakePrinter(address, cipher, verbose=verbose, port=port)
        self.created.append(printer)
        return printer


CFG = ("AA:BB:CC:DD:EE:FF", "cipher", "COM3")


class ConnectTests(unittest.TestCase):
    def test_connect_passes_config_and_closes(self):
        factory = Factory()
        service = PrinterService(factory)
        with service.connect(CFG) as printer:
            self.assertIs(printer, factory.created[0])
            self.assertEqual(printer.port, "COM3")
            self.assertEqual(printer.address, CFG[0])
        self.assertEqual(printer.entered, 1)
        self.assertEqual(printer.closed, 1)

    def test_connect_closes_on_error(self):
        factory = Factory()
        service = PrinterService(factory)
        with self.assertRaises(RuntimeError):
            with service.connect(CFG):
                raise RuntimeError("boom")
        self.assertEqual(factory.created[0].closed, 1)

    def test_default_factory_uses_module_printer(self):
        import mizink.printer_service as mod
        factory = Factory()
        old = mod.Printer
        mod.Printer = factory
        try:
            with PrinterService().connect(CFG) as printer:
                self.assertIs(printer, factory.created[0])
        finally:
            mod.Printer = old


class LeaseTests(unittest.TestCase):
    def test_lease_acquires_and_releases(self):
        lock = TrackingLock()
        service = PrinterService(lock=lock)
        with service.lease():
            self.assertTrue(lock.locked())
        self.assertFalse(lock.locked())
        self.assertEqual(lock.acquires, [(-1.0, True)])
        self.assertEqual(lock.releases, 1)

    def test_lease_releases_on_error(self):
        lock = TrackingLock()
        service = PrinterService(lock=lock)
        with self.assertRaises(RuntimeError):
            with service.lease():
                raise RuntimeError("boom")
        self.assertFalse(lock.locked())

    def test_lease_timeout_raises_port_busy(self):
        lock = TrackingLock()
        service = PrinterService(lock=lock)
        self.assertTrue(service.acquire(timeout=0))
        try:
            with self.assertRaises(PortBusy) as ctx:
                with service.lease(timeout=0):
                    pass
            self.assertIn("busy", str(ctx.exception))
            self.assertTrue(lock.locked())
        finally:
            service.release()

    def test_release_without_lease_is_safe(self):
        PrinterService().release()


class StatusTests(unittest.TestCase):
    def test_status_leases_connects_and_closes(self):
        lock = TrackingLock()
        factory = Factory()
        service = PrinterService(factory, lock=lock)
        result = service.status(CFG, timeout=4.0)
        self.assertEqual(result, {"category": "idle", "error": 0})
        self.assertEqual(factory.created[0].status_calls, [4.0])
        self.assertEqual(factory.created[0].closed, 1)
        self.assertEqual(len(lock.acquires), 1)
        self.assertFalse(lock.locked())

    def test_status_default_timeout(self):
        factory = Factory()
        service = PrinterService(factory)
        service.status(CFG)
        self.assertEqual(factory.created[0].status_calls, [15.0])

    def test_status_without_lease_does_not_touch_the_lock(self):
        lock = TrackingLock()
        factory = Factory()
        service = PrinterService(factory, lock=lock)
        result = service.status(CFG, timeout=2.0, lease=False)
        self.assertEqual(result["category"], "idle")
        self.assertEqual(lock.acquires, [])
        self.assertEqual(factory.created[0].status_calls, [2.0])


class StatusTelemetryTests(unittest.TestCase):
    def test_status_with_telemetry_default_timeout(self):
        factory = Factory()
        service = PrinterService(factory)
        service.status_with_telemetry(CFG)
        self.assertEqual(factory.created[0].status_calls, [15.0])

    def test_status_with_telemetry_leases_and_drains(self):
        lock = TrackingLock()
        factory = Factory()
        service = PrinterService(factory, lock=lock)
        status, telemetry = service.status_with_telemetry(CFG, timeout=4.0)
        self.assertEqual(status, {"category": "idle", "error": 0})
        self.assertEqual(telemetry, {"printed_total": 12, "finished_total": 10})
        printer = factory.created[0]
        self.assertEqual(printer.status_calls, [4.0])
        self.assertEqual(printer.telemetry_calls, 1)
        self.assertEqual(printer.closed, 1)
        self.assertEqual(len(lock.acquires), 1)
        self.assertFalse(lock.locked())

    def test_status_with_telemetry_without_lease(self):
        lock = TrackingLock()
        factory = Factory()
        service = PrinterService(factory, lock=lock)
        status, telemetry = service.status_with_telemetry(
            CFG, timeout=2.0, lease=False)
        self.assertEqual(status["category"], "idle")
        self.assertEqual(telemetry["printed_total"], 12)
        self.assertEqual(lock.acquires, [])
        self.assertEqual(factory.created[0].telemetry_calls, 1)

    def test_telemetry_drain_failure_keeps_the_status(self):
        factory = Factory()
        service = PrinterService(factory)
        original = factory.created

        def make_broken(address, cipher, verbose=False, port=None):
            printer = FakePrinter(address, cipher, verbose=verbose, port=port)
            original.append(printer)

            def boom():
                raise OSError("link lost")

            printer.poll_telemetry = boom
            return printer

        service._printer_factory = make_broken
        status, telemetry = service.status_with_telemetry(CFG)
        self.assertEqual(status, {"category": "idle", "error": 0})
        self.assertEqual(telemetry, {})
        self.assertEqual(factory.created[-1].closed, 1)


class PrintOneTests(unittest.TestCase):
    def test_print_one_forwards_and_returns(self):
        printer = FakePrinter(*CFG)
        service = PrinterService()
        progress = object()
        status = object()
        outcome = service.print_one(printer, "photo.jpg", copies=3, fit="contain",
                                    on_progress=progress, on_status=status,
                                    timeout=90.0)
        self.assertIs(outcome, printer.outcome)
        self.assertEqual(printer.print_calls, [{
            "source": "photo.jpg", "copies": 3, "fit": "contain",
            "on_progress": progress, "on_status": status,
            "timeout": 90.0, "wait": True,
        }])

    def test_print_one_defaults(self):
        printer = FakePrinter(*CFG)
        outcome = PrinterService().print_one(printer, "photo.jpg")
        self.assertIs(outcome, printer.outcome)
        call = printer.print_calls[0]
        self.assertEqual((call["copies"], call["fit"], call["timeout"]), (1, "cover", 120.0))
        self.assertIsNone(call["on_progress"])
        self.assertIsNone(call["on_status"])

    def test_timeout_raises_and_never_looks_printed(self):
        printer = FakePrinter(*CFG)
        printer.outcome = PrintOutcome(
            job_id=42, timed_out=True, job_state="processing",
            telemetry={"printed_total": 77},
        )
        service = PrinterService()
        with self.assertRaises(PrinterError) as ctx:
            service.print_one(printer, "photo.jpg", timeout=120.0)
        text = str(ctx.exception)
        self.assertIn("job 42", text)
        self.assertIn("120s", text)
        self.assertIn("processing", text)
        self.assertFalse(printer.outcome.completed)
        self.assertEqual(ctx.exception.outcome.telemetry["printed_total"], 77)

    def test_timeout_unknown_state(self):
        printer = FakePrinter(*CFG)
        printer.outcome = PrintOutcome(job_id=1, timed_out=True)
        with self.assertRaises(PrinterError) as ctx:
            PrinterService().print_one(printer, "photo.jpg", timeout=15.0)
        self.assertIn("(last state: unknown)", str(ctx.exception))
        self.assertIn("15s", str(ctx.exception))


class KeepaliveTests(unittest.TestCase):
    def test_tick_retimes_then_status(self):
        printer = FakePrinter(*CFG)
        service = PrinterService()
        result = service.keepalive_tick(printer, timeout=3.0)
        self.assertEqual(result, printer.status_result)
        self.assertEqual(printer.rpc_calls, [("retime", [], 3.0)])
        self.assertEqual(printer.status_calls, [3.0])

    def test_pause_between_rpcs_skips_status(self):
        printer = FakePrinter(*CFG)
        service = PrinterService()
        result = service.keepalive_tick(
            printer, timeout=2.5, should_continue=lambda: False
        )
        self.assertIsNone(result)
        self.assertEqual(printer.rpc_calls, [("retime", [], 2.5)])
        self.assertEqual(printer.status_calls, [])

    def test_continue_is_called_after_retime(self):
        printer = FakePrinter(*CFG)
        calls = []
        service = PrinterService()
        service.keepalive_tick(
            printer,
            should_continue=lambda: calls.append(printer.rpc_calls[:]) or True,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(printer.status_calls, [3.0])


if __name__ == "__main__":
    unittest.main()
