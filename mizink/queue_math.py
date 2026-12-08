"""Pure queue/paper math for the print queue (no Tk, no customtkinter).

These live outside `gui.py` so the hardware-free test suite can exercise them
without the `.[gui]` extra (customtkinter) installed.
"""

from __future__ import annotations


def fotos_pendientes(total: int, impresas: int) -> int:
    """Photos still to print in the active queue; never negative.

    The paper banner must count what is *left*, not the whole list: while a
    queue prints, the sheets already consumed are gone from `paper_remaining`
    too, so counting every loaded photo made the warning appear mid-queue even
    when the rest fit.
    """
    return max(0, int(total) - int(impresas))


def hojas_necesarias(pendientes: int, copias: int) -> int:
    """Sheets needed by the photos that are still queued, copies included."""
    return max(0, int(pendientes)) * max(1, int(copias))


def recortar_impresas(fotos, impresas: int) -> list:
    """Return the photos still pending after the first `impresas` were printed.

    After a cancel or a mid-queue error the already-printed photos must leave the
    queue, otherwise the next Imprimir reprints them and burns paper (F-07).
    """
    fotos = list(fotos)
    if impresas <= 0:
        return fotos
    return fotos[min(impresas, len(fotos)):]


def hojas_consumidas(prt_copies, copias: int) -> int:
    """Sheets a job actually consumed.

    Trust the printer's own `prt_copies` when it reported one (0 means none were
    printed); otherwise fall back to the requested `copias` as the upper bound.
    This drives the per-photo counter fallback and the partial-job accounting
    after a no-paper error (F-08); the lifetime counter corrects it when it
    arrives (audit 4.3).
    """
    if prt_copies is not None:
        return max(0, int(prt_copies))
    return max(1, int(copias))
