"""Bluetooth Classic transport over an OS serial port (Windows SPP COM, Linux rfcomm).

The printer speaks the Hannto protocol over RFCOMM channel 1 (Serial Port Profile).
Windows exposes the paired SPP service as an outgoing COM port; Linux exposes it as
``/dev/rfcomm0`` after ``rfcomm bind``. Either way this module only moves bytes:
framing, encryption and the print lifecycle live above it.

An idle link is dropped by the printer after ~15 s, so ``Connection.keep_alive`` pings it.
"""

from __future__ import annotations

import os
import re
import sys
import time

import serial
from serial.tools import list_ports as _list_ports

RFCOMM_CHANNEL = 1
SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"
DEFAULT_BAUD = 115200
READ_TIMEOUT = 0.2
WRITE_TIMEOUT = 2.0


def _hex_only(value: str) -> str:
    """Keep only hex digits, so MACs match regardless of separators or case."""
    return re.sub(r"[^0-9A-F]", "", value.upper())


def list_spp_ports(mac: str | None = None) -> list[tuple[str, str, str]]:
    """Return ``(device, description, hwid)`` for Bluetooth serial ports.

    Pass ``mac`` to keep only the port whose hardware id contains that address. Windows
    puts the remote address in ``BTHENUM\\..._<MAC12>_...``; Linux has no such id, so
    pass ``/dev/rfcomm0`` explicitly there.
    """
    want = _hex_only(mac) if mac else None
    out = []
    for p in _list_ports.comports():
        hwid = (p.hwid or "").upper()
        if not any(tag in hwid for tag in ("BTHENUM", "00001101", "BLUETOOTH")):
            continue
        if want and want not in _hex_only(hwid):
            continue
        out.append((p.device, p.description or "", p.hwid or ""))
    return out


def _linux_rfcomm_ports() -> list[str]:
    if not sys.platform.startswith("linux"):
        return []
    import glob

    return sorted(glob.glob("/dev/rfcomm*"))


def find_spp_port(mac: str) -> str:
    """Find the serial port for ``mac``, or raise a ``ConnectionError`` with next steps."""
    ports = list_spp_ports(mac)
    if ports:
        return ports[0][0]

    linux = _linux_rfcomm_ports()
    if linux:
        return linux[0]

    seen = list_spp_ports()
    detail = ""
    if seen:
        detail = "\nBluetooth serial ports found (none matched " + mac + "):\n" + "\n".join(
            f"  {dev}  {desc}  [{hwid}]" for dev, desc, hwid in seen)
    raise ConnectionError(
        f"no Bluetooth SPP serial port found for {mac}.\n"
        "  - Pair the printer in Windows Settings > Bluetooth (PIN 0000, then 1234 if needed).\n"
        "  - Open bthprops.cpl > COM Ports and make sure an Outgoing port exists for it.\n"
        "  - Or pass --port COMx / set MIZINK_PORT to use a specific port."
        + detail
    )


class Connection:
    """An open serial link to the printer. Use as a context manager."""

    def __init__(self, address: str, on_data=None, verbose: bool = False,
                 port: str | None = None):
        self.address = address
        self.port = port or os.environ.get("MIZINK_PORT") or None
        self.verbose = verbose
        self._external_sink = on_data
        self._rx = bytearray()
        self._ser: serial.Serial | None = None
        self._lost = False

    # -- lifecycle -------------------------------------------------------
    def open(self, timeout: float = 25.0) -> "Connection":
        """Open the serial port.

        ``timeout`` is accepted for parity with the macOS transport and is unused:
        opening a serial port is immediate, while a missing printer is reported by the
        request timeout above this layer.
        """
        port = self.port or find_spp_port(self.address)
        try:
            self._ser = serial.Serial(
                port,
                baudrate=DEFAULT_BAUD,
                timeout=READ_TIMEOUT,
                write_timeout=WRITE_TIMEOUT,
            )
        except (serial.SerialException, OSError) as e:
            self._ser = None
            raise ConnectionError(
                f"could not open {port}: {e}\n"
                "  - Close other apps using the port (another mizink GUI/CLI, Bluetooth\n"
                "    file transfer, terminals).\n"
                "  - If the printer is off or unreachable, turn it on and retry.\n"
                "  - If it keeps failing, unpair and re-pair the printer."
            ) from e
        self._lost = False
        self._rx.clear()
        if self.verbose:
            print(f"opened {port} for {self.address}")
        return self

    def close(self) -> None:
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except (serial.SerialException, OSError):
                pass
        self._rx.clear()
        self._lost = False

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    @property
    def is_open(self) -> bool:
        """Best-effort link state.

        A dead RFCOMM link is reported by the next read/write (`_lost`); Windows keeps
        the COM handle "open" after the printer silently drops an idle link, so the
        protocol layer's request timeout is the real detector. Keep pings below the
        printer's ~15 s idle window.
        """
        return self._ser is not None and self._ser.is_open and not self._lost

    # -- io --------------------------------------------------------------
    def _sink(self, data: bytes) -> None:
        if not data:
            return
        self._rx.extend(data)
        if self._external_sink:
            self._external_sink(data)

    def write(self, frame: bytes) -> None:
        if self._ser is None or not self.is_open:
            raise ConnectionError("serial port is not open")
        try:
            sent = self._ser.write(frame)
        except (serial.SerialException, OSError) as e:
            self._lost = True
            raise ConnectionError(
                f"write failed: {e}; the printer may have dropped the link"
            ) from e
        if sent != len(frame):
            self._lost = True
            raise ConnectionError(f"short write ({sent}/{len(frame)} bytes); link lost?")

    def read_available(self) -> bytes:
        """Drain whatever arrived; never blocks beyond the short serial read timeout."""
        if self._ser is None or not self.is_open:
            return b""
        try:
            waiting = self._ser.in_waiting
            if waiting:
                self._sink(self._ser.read(waiting))
        except (serial.SerialException, OSError):
            self._lost = True
            return b""
        data = bytes(self._rx)
        self._rx.clear()
        return data

    def pump(self, seconds: float) -> None:
        """Read into the buffer for ``seconds``, without waiting past that deadline."""
        end = time.monotonic() + max(0.0, seconds)
        while self._ser is not None and self.is_open:
            try:
                waiting = self._ser.in_waiting
                if waiting:
                    self._sink(self._ser.read(waiting))
                    # Keep honoring the deadline even while data keeps arriving:
                    # a chatty stream must not make pump() run forever. Leftover
                    # bytes stay in `_rx` and are drained by the next read_available.
                    if time.monotonic() >= end:
                        return
                    continue
            except (serial.SerialException, OSError):
                self._lost = True
                return
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.005, remaining))

    def keep_alive(self, ping, interval: float = 5.0, on_status=None) -> None:
        """Block while the link is up, sending ``ping()`` every ``interval`` seconds."""
        last = 0.0
        while self.is_open:
            self.pump(0.2)
            now = time.monotonic()
            if now - last >= interval:
                last = now
                reply = ping()
                if on_status:
                    on_status(reply)
        raise ConnectionError("link dropped")
