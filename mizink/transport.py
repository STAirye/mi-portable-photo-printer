"""Platform-selected Bluetooth transport.

macOS opens RFCOMM channel 1 through IOBluetooth (``transport_macos``, pyobjc). Windows
and Linux use an OS serial port (``transport_serial``, pyserial): an outgoing COM port
created when the printer is paired, or ``/dev/rfcomm0`` after ``rfcomm bind``.

Override the automatic choice with ``MIZINK_TRANSPORT=macos`` or ``MIZINK_TRANSPORT=serial``.
Everything above this module only sees the ``Connection`` interface.
"""

from __future__ import annotations

import os
import sys

_CHOICE = (os.environ.get("MIZINK_TRANSPORT") or "").strip().lower()

if _CHOICE not in ("", "auto", "macos", "serial"):
    raise ValueError(
        "MIZINK_TRANSPORT must be 'macos', 'serial' or 'auto' "
        f"(got {os.environ.get('MIZINK_TRANSPORT')!r})"
    )

if _CHOICE == "macos" or (_CHOICE in ("", "auto") and sys.platform == "darwin"):
    from .transport_macos import Connection, RFCOMM_CHANNEL
else:
    from .transport_serial import Connection, RFCOMM_CHANNEL

__all__ = ["Connection", "RFCOMM_CHANNEL"]
