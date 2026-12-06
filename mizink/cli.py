"""Command-line interface: `mizink status | info | print | keepalive`."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .config import resolve_address, resolve_cipher, resolve_port
from .printer import Printer, PrinterError


def _common(ap):
    ap.add_argument("--address", help="printer MAC (else MIZINK_ADDRESS / config file)")
    ap.add_argument("--token", help="printer miio token, 24 hex chars (see docs/GET_KEY.md)")
    ap.add_argument("--keystream", help="path to a recovered keystream file (alternative to --token)")
    ap.add_argument("--port", help="serial port override, e.g. COM7 (else discovered from the MAC)")
    ap.add_argument("-v", "--verbose", action="store_true")


def _open(a) -> Printer:
    # Return an unconnected Printer; callers use `with _open(a) as p:` which connects
    # via __enter__. (Connecting here too would open ch1 twice and orphan the live one.)
    cipher = resolve_cipher(a.token, a.keystream)
    return Printer(resolve_address(a.address), cipher, verbose=a.verbose,
                   port=resolve_port(a.port))


def _battery_pct(status: dict):
    """The percentage; `battery` is a status code on this firmware, never a %."""
    return status.get("battery_pct")


def _battery_display(status: dict) -> str:
    """`87%` or `unknown` — never a status code masquerading as a percentage."""
    pct = _battery_pct(status)
    return f"{pct}%" if pct is not None else "unknown"


def cmd_status(a):
    with _open(a) as p:
        st = p.status()
        print(f"category   : {st.get('category')} / {st.get('sub_category')}")
        print(f"battery    : {_battery_display(st)}")
        print(f"error      : {st.get('error')}")


def cmd_info(a):
    with _open(a) as p:
        info = p.device_info()
        for k in ("fw_ver", "hw_ver", "mac", "sn_pcba", "sku", "did"):
            if k in info:
                print(f"{k:9}: {info[k]}")


def cmd_print(a):
    if not (1 <= a.copies <= 9):
        # The GUI caps copies at 9; the CLI must reject 0/negative/absurd values
        # before connecting instead of sending them to the printer (F-25).
        sys.exit("error: --copies must be between 1 and 9")
    if a.no_wait and len(a.image) > 1:
        sys.exit("--no-wait only applies to a single image (the printer prints one job at a time)")
    missing = [img for img in a.image if not Path(img).is_file()]
    if missing:
        if len(missing) == 1:
            sys.exit(f"error: image not found: {missing[0]}")
        sys.exit(f"error: images not found: {', '.join(missing)}")
    with _open(a) as p:
        st = p.status()
        print(f"printer: {st.get('category')}/{st.get('sub_category')}, battery {_battery_display(st)}")

        def prog(i, n):
            if i % 40 == 0 or i == n:
                print(f"  sending {i}/{n}", flush=True)

        def status(s):
            if "event" not in s:
                err = s.get("error")
                extra = f"  error={err}" if err else ""
                print(f"  {s.get('category')}/{s.get('sub_category')}{extra}", flush=True)

        if len(a.image) == 1:
            outcomes = [p.print_image(a.image[0], copies=a.copies, fit=a.fit,
                                      on_progress=prog, on_status=status,
                                      wait=not a.no_wait)]
        else:
            outcomes = p.print_many(a.image, copies=a.copies, fit=a.fit,
                                    on_progress=prog, on_status=status)
        jobs = [o.job_id for o in outcomes]
        print(f"done, job_id(s)={jobs}")
        ji = p.last_job_info
        if ji:
            print(f"  last job_state={ji.get('job_state')} copies={ji.get('prt_copies')} "
                  f"print_time={ji.get('print_time')}ms")
        tm = p.last_telemetry
        if tm.get("printed_total") is not None:
            print(f"  lifetime prints: {tm['printed_total']} (finished {tm['finished_total']})")
        if any(o.idle_after_processing for o in outcomes):
            print("note: a job finished via the idle-after-processing heuristic "
                  "(job_info never said 'finished'); verify the sheet", file=sys.stderr)
        failed = [o for o in outcomes if o.timed_out]
        if failed:
            sys.exit(f"error: print job(s) {[o.job_id for o in failed]} did not report "
                     f"finished within the timeout")


def cmd_keepalive(a):
    import os

    def paused():
        return bool(a.pause_file) and os.path.exists(a.pause_file)

    if a.interval <= 0:
        sys.exit("error: --interval must be > 0")

    while True:
        if paused():
            time.sleep(1)
            continue
        try:
            with _open(a) as p:
                print(f"connected to {p.address}; holding link with retime (Ctrl+C to stop)", flush=True)
                last = None
                # A dropped link is detected by the next rpc/status (PrinterError
                # "link lost" or a reply timeout), not by watching is_open: on
                # Windows the COM handle can stay open after the RFCOMM link dies.
                while not paused():
                    p.rpc("retime", [])          # reset the ~10-min idle auto-off timer
                    st = p.status()
                    pct = _battery_display(st)
                    if pct != last:
                        last = pct
                        print(time.strftime('%H:%M:%S'), st.get("category"),
                              pct, flush=True)
                    end = time.monotonic() + a.interval
                    while time.monotonic() < end and p.conn.is_open and not paused():
                        p.conn.pump(0.2)
                print("pause file present; releasing link", flush=True)
        except KeyboardInterrupt:
            print("\nstopped")
            return
        except Exception as e:  # link dropped / open failed
            if not a.reconnect:
                raise PrinterError(f"link dropped ({e}); rerun with --reconnect") from e
            print(f"link issue ({e}); reconnecting in {a.interval}s", flush=True)
            time.sleep(a.interval)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mizink",
                                 description="Drive the Mi Portable Photo Printer (ZINK) over Bluetooth without Mi Home.")
    ap.add_argument("--version", action="version", version=f"mizink {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="print battery + state"); _common(s); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("info", help="firmware / serial / mac"); _common(s); s.set_defaults(fn=cmd_info)

    s = sub.add_parser("print", help="print an image file")
    _common(s)
    s.add_argument("image", nargs="+", help="one or more image files (printed in sequence)")
    s.add_argument("--copies", type=int, default=1)
    s.add_argument("--fit", choices=["cover", "contain", "stretch"], default="cover")
    s.add_argument("--no-wait", action="store_true",
                   help="single image only: return once sent, don't poll to completion")
    s.set_defaults(fn=cmd_print)

    s = sub.add_parser("keepalive", help="hold the link open and keep the printer awake (retime)")
    _common(s)
    s.add_argument("--interval", type=float, default=10.0,
                   help="seconds between retime pings (below the ~15 s idle drop)")
    s.add_argument("--reconnect", action="store_true",
                   help="reconnect if the link drops (without it, the command exits with an error)")
    s.add_argument("--pause-file", help="release the link while this file exists (lets another "
                                        "process, e.g. `mizink print`, use the single channel)")
    s.set_defaults(fn=cmd_keepalive)

    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except KeyboardInterrupt:
        sys.exit(130)
    except PrinterError as e:
        sys.exit(f"error: {e}")
    except (OSError, ValueError) as e:
        # ConnectionError (printer off/port busy), FileNotFoundError (missing
        # keystream/image), PermissionError, a bad token, etc. -> one clean line,
        # never a traceback.
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
