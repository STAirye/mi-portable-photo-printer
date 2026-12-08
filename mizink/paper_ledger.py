"""Paper ledger: the optional sheet counter and its warning state.

Extracted from gui.py (audit 4.2). No Tk and no customtkinter, so the hardware-
free test suite can exercise the paper accounting directly.

The printer does not report remaining sheets. It does report a lifetime print
counter in `event.big_data.total.printed` when a job finishes. The ledger keeps
the counter reading from when the current pack was opened (`baseline`) and the
last reading seen (`counter`), so:

    sheets_used = counter - baseline
    remaining = total - sheets_used

That is the source of truth when available: it counts a job that resumed after
a -7101 pause outside the GUI, a CLI print between GUI runs, and multi-copy
jobs, without guessing from `prt_copies`. The manual counter remains the
fallback until the first reading arrives (and for "Adjust...").
"""

from __future__ import annotations

from dataclasses import dataclass

from .queue_math import fotos_pendientes, hojas_necesarias


def pref_int(value) -> int:
    """A non-negative int from a preferences value (missing/garbage -> 0)."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def counter_int(value):
    """A lifetime-counter reading, or None when it is missing/unusable/negative."""
    if value is None or isinstance(value, bool):
        return None
    try:
        reading = int(value)
    except (TypeError, ValueError):
        return None
    return reading if reading >= 0 else None


@dataclass(frozen=True)
class PaperWarning:
    """What the paper banner should say, if anything."""

    kind: str          # "no_paper" (0 left) or "need" (not enough for the queue)
    photos: int        # photos still queued
    copies: int        # copies per photo
    needed: int        # sheets the pending photos need
    remaining: int     # sheets the ledger says are left


class PaperLedger:
    """Sheet counter reconciled with the printer's lifetime print counter."""

    NO_PAPER = "no_paper"
    NEED = "need"

    def __init__(self, total=0, remaining=0, baseline=None, counter=None):
        self.total = pref_int(total)
        self.remaining = pref_int(remaining)
        self.baseline = counter_int(baseline)
        self.counter = counter_int(counter)
        if self.baseline is None or self.counter is None:
            # Half an anchor is no anchor: wait for a complete reading.
            self.baseline = None
            self.counter = None

    @classmethod
    def from_prefs(cls, prefs) -> "PaperLedger":
        if not isinstance(prefs, dict):
            return cls()
        return cls(
            prefs.get("paper_total"),
            prefs.get("paper_remaining"),
            prefs.get("paper_baseline"),
            prefs.get("paper_counter"),
        )

    def to_prefs(self) -> dict:
        return {
            "paper_total": self.total,
            "paper_remaining": self.remaining,
            "paper_baseline": self.baseline,
            "paper_counter": self.counter,
        }

    @property
    def enabled(self) -> bool:
        """False when the optional counter is off (paper_total == 0)."""
        return self.total > 0

    @property
    def anchored(self) -> bool:
        """True once a lifetime-counter reading is the source of truth."""
        # The constructor and every mutator keep baseline/counter together.
        return self.enabled and self.baseline is not None

    @property
    def low(self) -> bool:
        """Two sheets or fewer: the GUI paints the remaining count in amber."""
        return self.enabled and self.remaining <= 2

    def new_pack(self, total, *, printed_total=None) -> None:
        """Start a pack of `total` sheets.

        `printed_total` is a fresh lifetime-counter reading, when the caller has
        one. Otherwise the last known reading is reused (audit 4.3: "or the last
        known value"): a sheet the printer prints later, even with the GUI
        disconnected, is then counted against the new pack. With no known
        counter the first reading anchors itself to the manual count.
        """
        total = pref_int(total)
        reading = counter_int(printed_total)
        if reading is None:
            reading = self.counter
        self.total = total
        self.remaining = total
        self.baseline = reading
        self.counter = reading

    def adjust(self, remaining) -> None:
        """Correct the remaining count by hand and keep the telemetry aligned."""
        remaining = pref_int(remaining)
        self.remaining = remaining
        self.total = max(self.total, remaining)
        if self.counter is not None and self.enabled:
            # The user's count is the truth at the current lifetime reading;
            # move the anchor so the next event continues from it.
            self.baseline = self.counter - (self.total - remaining)
        else:
            self.baseline = None
            self.counter = None

    def consume(self, sheets) -> int:
        """Deduct sheets provisionally (clamped at 0); returns the deduction.

        With an anchor the next `observe()` replaces this with the exact
        lifetime-counter value. Keeping it makes the display right when the
        unsolicited event is missed.
        """
        if not self.enabled:
            return 0
        sheets = pref_int(sheets)
        before = self.remaining
        self.remaining = max(0, before - sheets)
        return before - self.remaining

    def observe(self, printed_total):
        """Reconcile with a lifetime `total.printed` reading.

        Returns the change in `remaining` (sheets deducted, negative if the
        reading restored sheets), or None when the reading is unusable or the
        counter is off.
        """
        reading = counter_int(printed_total)
        if reading is None or not self.enabled:
            return None
        before = self.remaining
        if self.baseline is None:
            # First reading: anchor at the current manual state. Do not deduct
            # the whole lifetime total; the pack started at an unknown counter.
            self.baseline = reading - (self.total - self.remaining)
        elif reading < self.counter:
            # The counter went backwards (firmware reset / another printer):
            # re-anchor at the manual state instead of inflating the usage.
            self.baseline = reading - (self.total - self.remaining)
        elif reading == self.counter:
            # A repeated (or stale) reading must not undo a provisional
            # `consume()` while the next job's event is still in flight.
            return 0
        else:
            used = reading - self.baseline
            self.remaining = max(0, min(self.total, self.total - used))
        self.counter = reading
        return before - self.remaining

    def warning(self, pending_photos, copies) -> "PaperWarning | None":
        """The non-blocking banner state for the photos still queued."""
        photos = fotos_pendientes(int(pending_photos), 0)
        copies = max(1, int(copies))
        if not self.enabled or photos <= 0:
            return None
        needed = hojas_necesarias(photos, copies)
        if needed <= self.remaining:
            return None
        kind = self.NO_PAPER if self.remaining <= 0 else self.NEED
        return PaperWarning(kind, photos, copies, needed, self.remaining)

    def trim_limit(self, copies) -> int:
        """How many pending photos fit in the remaining sheets."""
        return self.remaining // max(1, int(copies))
