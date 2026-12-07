"""Manual paper ledger: the optional sheet counter and its warning state.

Extracted from gui.py (audit 4.2). No Tk and no customtkinter, so the hardware-
free test suite can exercise the paper accounting directly.

The printer does not report remaining sheets; this ledger is the app-side
counter the user maintains with "New pack..." / "Adjust...". The banner is a
non-blocking warning, never a gate.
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


@dataclass(frozen=True)
class PaperWarning:
    """What the paper banner should say, if anything."""

    kind: str          # "no_paper" (0 left) or "need" (not enough for the queue)
    photos: int        # photos still queued
    copies: int        # copies per photo
    needed: int        # sheets the pending photos need
    remaining: int     # sheets the ledger says are left


class PaperLedger:
    """Manual sheet counter plus the "a cut-off job may resume" pending flag."""

    NO_PAPER = "no_paper"
    NEED = "need"

    def __init__(self, total=0, remaining=0, pending=False, pending_sheets=1):
        self.total = pref_int(total)
        self.remaining = pref_int(remaining)
        self.pending = bool(pending)
        self.pending_sheets = pref_int(pending_sheets)

    @classmethod
    def from_prefs(cls, prefs) -> "PaperLedger":
        if not isinstance(prefs, dict):
            return cls()
        return cls(prefs.get("paper_total"), prefs.get("paper_remaining"))

    def to_prefs(self) -> dict:
        return {"paper_total": self.total, "paper_remaining": self.remaining}

    @property
    def enabled(self) -> bool:
        """False when the optional counter is off (paper_total == 0)."""
        return self.total > 0

    @property
    def low(self) -> bool:
        """Two sheets or fewer: the GUI paints the remaining count in amber."""
        return self.enabled and self.remaining <= 2

    def new_pack(self, total, *, acknowledge_pending: bool = False) -> None:
        """Start a pack of total sheets, optionally deducting a cut-off job.

        The GUI asks before acknowledging; keeping that choice here makes the
        accounting testable without dialogs.
        """
        total = pref_int(total)
        remaining = total
        if self.pending and acknowledge_pending:
            remaining = max(0, total - self.pending_sheets)
        self.pending = False
        self.total = total
        self.remaining = remaining

    def adjust(self, remaining) -> None:
        """Correct the remaining count by hand; the total never goes below it."""
        remaining = pref_int(remaining)
        self.remaining = remaining
        self.total = max(self.total, remaining)
        self.pending = False

    def mark_pending(self, sheets) -> None:
        """A job was cut off by a no-paper error: it may resume by itself."""
        self.pending = True
        self.pending_sheets = pref_int(sheets)

    def consume(self, sheets) -> int:
        """Deduct sheets (clamped at 0); returns how many were deducted."""
        if not self.enabled:
            return 0
        sheets = pref_int(sheets)
        before = self.remaining
        self.remaining = max(0, before - sheets)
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
