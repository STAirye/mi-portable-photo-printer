"""The print queue: order, cancellation, per-photo outcomes and sheet counts.

Extracted from gui.py (audit 4.2). No Tk. The run() method is the worker body
the GUI starts in a thread: it talks to a PrinterService and reports through a
plain emit(kind, payload) callable, so the whole queue can be tested with a
fake service.
"""

from __future__ import annotations

import threading
from pathlib import Path

from .printer import PrintOutcome
from .queue_math import hojas_consumidas, recortar_impresas


class PrintQueue:
    """One print run over a snapshot of photos."""

    def __init__(self, photos, copies: int = 1, fit: str = "contain"):
        self.photos = [Path(p) for p in photos]
        self.copies = max(1, int(copies))
        self.fit = fit
        self.index = 0                  # photos completed (the next one to print)
        self.outcomes: list[PrintOutcome] = []
        self.sheets_used = 0
        self.last_sheets = 0
        self.cancel_event = threading.Event()

    # -- state -----------------------------------------------------------
    @property
    def total(self) -> int:
        return len(self.photos)

    @property
    def printed(self) -> int:
        return self.index

    @property
    def pending(self) -> int:
        return max(0, self.total - self.index)

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        """Stop before the next photo; the current printer job still finishes."""
        self.cancel_event.set()

    def next_photo(self):
        return self.photos[self.index] if self.index < self.total else None

    def remaining_photos(self) -> list:
        return recortar_impresas(self.photos, self.index)

    # -- outcomes --------------------------------------------------------
    def record(self, outcome) -> int:
        """Account for one finished photo; returns the sheets it consumed."""
        sheets = hojas_consumidas(outcome.prt_copies, self.copies)
        self.outcomes.append(outcome)
        self.index += 1
        self.sheets_used += sheets
        self.last_sheets = sheets
        return sheets

    @staticmethod
    def failure_sheets(exc, copies: int) -> int:
        """Sheets a failed job likely consumed (a no-paper multi-copy job)."""
        outcome = getattr(exc, "outcome", None)
        return hojas_consumidas(
            outcome.prt_copies if outcome is not None else None, copies
        )

    @staticmethod
    def printed_total(outcome) -> int | None:
        """The lifetime counter carried by an outcome, when the printer sent it."""
        telemetry = getattr(outcome, "telemetry", None)
        if not isinstance(telemetry, dict):
            return None
        return telemetry.get("printed_total")

    @classmethod
    def failure_printed_total(cls, exc) -> int | None:
        """The lifetime counter carried by a failed job, when available."""
        return cls.printed_total(getattr(exc, "outcome", None))

    # -- worker ----------------------------------------------------------
    def run(self, service, cfg, emit) -> None:
        """Print the queue through service, reporting on emit.

        Events mirror the old GUI worker: estado / log / prog / evento /
        hecho / fin / cancelado / err. The connection is closed before the
        terminal event, so the keepalive cannot reopen the port while it is
        still held.
        """
        jobs = []
        try:
            with service.connect(cfg) as printer:
                emit(("estado", printer.status()))
                for i, photo in enumerate(self.photos, 1):
                    if self.cancelled:
                        break
                    emit(("log", f"[{i}/{self.total}] {Path(photo).name}"))
                    outcome = service.print_one(
                        printer,
                        photo,
                        copies=self.copies,
                        fit=self.fit,
                        # A 2x3 ZINK print takes ~50 s; 120 s bounds how long
                        # a stuck poll can keep the COM port open.
                        timeout=120.0,
                        on_progress=lambda a, b: emit(("prog", (a, b))),
                        on_status=lambda status: emit(("evento", status)),
                    )
                    jobs.append(outcome.job_id)
                    sheets = self.record(outcome)
                    # One photo (with its copies) finished: report it now,
                    # while the rest of the queue keeps printing. The lifetime
                    # counter, when present, lets the GUI account exactly.
                    emit(("hecho", (i, self.total, sheets,
                                    self.printed_total(outcome))))
                    if self.cancelled:
                        break
            if self.cancelled:
                emit(("cancelado", jobs))
            else:
                emit(("fin", jobs))
        except Exception as e:  # noqa: BLE001 - the GUI reports any failure
            emit(("err", (e, self.failure_sheets(e, self.copies),
                          self.failure_printed_total(e))))
