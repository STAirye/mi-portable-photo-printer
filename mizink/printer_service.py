"""The printer side of the GUI: one port lease, connect, status, print one.

Extracted from gui.py (audit 4.2). No Tk. The keepalive worker, the status
worker and the print worker all go through this service, so only one of them
can own the COM port at a time.
"""

from __future__ import annotations

import contextlib
import threading

from .printer import Printer, PrinterError, PrintOutcome


class PortBusy(RuntimeError):
    """The printer port lease could not be acquired in time."""


class PrinterService:
    """Owns the single port lease and the Printer lifecycle."""

    def __init__(self, printer_factory=None, lock=None):
        # Look the factory up at connect time (not here) so tests and the A/B
        # harness can patch mizink.printer_service.Printer after construction.
        self._printer_factory = printer_factory
        self._lock = lock or threading.Lock()

    # -- port lease ------------------------------------------------------
    def acquire(self, timeout: float = -1.0) -> bool:
        return self._lock.acquire(timeout=timeout)

    def release(self) -> None:
        try:
            self._lock.release()
        except RuntimeError:
            pass

    @contextlib.contextmanager
    def lease(self, timeout: float = -1.0):
        if not self.acquire(timeout):
            raise PortBusy("printer port is busy")
        try:
            yield self
        finally:
            self.release()

    # -- printer ---------------------------------------------------------
    @contextlib.contextmanager
    def connect(self, cfg):
        """Open one printer; the caller already owns (or does not need) the lease."""
        address, cipher, port = cfg
        factory = self._printer_factory or Printer
        with factory(address, cipher, port=port) as printer:
            yield printer

    def status(self, cfg, timeout: float = 15.0, lease: bool = True) -> dict:
        """Query mixed_status; lease=False when the caller already holds it."""

        def query():
            with self.connect(cfg) as printer:
                return printer.status(timeout=timeout)

        if not lease:
            return query()
        with self.lease():
            return query()

    def status_with_telemetry(self, cfg, timeout: float = 15.0, lease: bool = True):
        """mixed_status plus any unsolicited counters that arrived meanwhile.

        Returns `(status, telemetry)`; telemetry may be empty. This is the
        "reconcile on the next status" hook from audit 4.3: a big_data event
        left over from a job can be drained here and fed to the paper ledger.
        """

        def query():
            with self.connect(cfg) as printer:
                status = printer.status(timeout=timeout)
                try:
                    telemetry = printer.poll_telemetry()
                except OSError:
                    # The status already arrived; a link drop while draining
                    # the optional counters must not fail the query.
                    telemetry = {}
                return status, telemetry

        if not lease:
            return query()
        with self.lease():
            return query()

    def print_one(self, printer, source, copies: int = 1, fit: str = "cover",
                  on_progress=None, on_status=None,
                  timeout: float = 120.0) -> PrintOutcome:
        """Print one photo; a timeout becomes a PrinterError (never "printed")."""
        outcome = printer.print_image(
            source,
            copies=copies,
            fit=fit,
            timeout=timeout,
            on_progress=on_progress,
            on_status=on_status,
        )
        if outcome.timed_out:
            error = PrinterError(
                f"print job {outcome.job_id} did not report finished within "
                f"{timeout:.0f}s (last state: {outcome.job_state or 'unknown'})"
            )
            # Carry the partial outcome so the caller can still reconcile the
            # lifetime counter (audit 4.3) without treating the job as printed.
            error.outcome = outcome
            raise error
        return outcome

    def keepalive_tick(self, printer, timeout: float = 3.0, should_continue=None):
        """One retime+status beat. Returns None if a pause arrived in between."""
        printer.rpc("retime", [], timeout=timeout)
        if should_continue is not None and not should_continue():
            return None
        return printer.status(timeout=timeout)
