"""High-level driver: connect, query status, print an image."""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field

from . import image as _image
from .crypto import Cipher
from .protocol import (
    build_frame, parse_frames, CH_JSON, CH_FILE, REQUEST,
    ENC_JSON, ENC_HEX, ENCTYPE_MIJIA,
)
from .transport import Connection

CHUNK = 924  # JPEG bytes per file frame (4-byte job id is prepended => 928-byte body)
ERR_BUSY = -8006      # print_job: busy / not yet ready, retried
ERR_NOT_READY = -8002  # print_job: rejected before transfer (paper/cover/battery?)


class PrinterError(RuntimeError):
    pass


class RpcError(PrinterError):
    """A JSON-RPC error reply from the printer (the `error` member of a reply)."""

    def __init__(self, method: str, code, message=None):
        self.method = method
        self.code = code
        self.message = message
        if code is not None:
            text = f"{method} error {code}"
            if message:
                text += f": {message}"
        else:
            text = f"{method} error"
            if message:
                text += f": {message}"
        super().__init__(text)


# print_job errors arrive before any image bytes are sent; the printer refuses the job.
_PRINT_JOB_HINTS = {
    ERR_NOT_READY: "printer not ready: check paper, cover, battery/power, wait "
                   "for the current job, or let it cool after many prints",
}


def _job_rejection_message(code) -> str:
    hint = _PRINT_JOB_HINTS.get(code)
    return f"print_job rejected (error {code})" + (f" - {hint}" if hint else "")


# Codes seen in the Hannto printer family (the Mi Home app shows the same numbers).
# They arrive in `mixed_status.error` while a job is paused; the job does not finish.
_ERROR_HINTS = {
    # Observed on this unit (fw 1.1.4_0106) when the tray ran out mid-job.
    -7101: "no photo paper, or the sheet could not be loaded (check the tray)",
    -7103: "no photo paper detected (check the tray and the orange Smart Sheet)",
    -7105: "paper pickup error (power-cycle; do not force the sheet)",
}


def _check_status(status: dict) -> None:
    """Raise if the printer is paused on an error instead of waiting for a timeout."""
    error = status.get("error")
    if not error:
        return
    hint = _ERROR_HINTS.get(error)
    detail = f" - {hint}" if hint else ""
    raise PrinterError(
        f"printer error {error}{detail} "
        f"(state {status.get('category')}/{status.get('sub_category')})"
    )


def _rpc_result(reply, method: str):
    """Unwrap a JSON-RPC reply's ``result``, raising ``RpcError`` on an error reply.

    ``rpc()`` returns the whole decoded reply object; an error reply is
    ``{"id": N, "error": {"code": ..., "message": ...}}``. The status/job/info
    wrappers must not silently treat that as an empty result.
    """
    if not isinstance(reply, dict):
        raise PrinterError(f"{method}: unexpected reply {reply!r}")
    err = reply.get("error")
    if not err:
        return reply.get("result")
    if isinstance(err, dict):
        code = err.get("code")
        message = err.get("message")
    else:
        code = None
        message = str(err)
    raise RpcError(method, code, message)


@dataclass
class PrintOutcome:
    """The result of one `print_image` call: did the job actually finish?"""

    job_id: int
    finished: bool = False             # job_info reported job_state == "finished"
    idle_after_processing: bool = False  # printer went idle after being seen processing
    timed_out: bool = False            # neither signal arrived within the timeout
    job_state: str | None = None       # last job_info.job_state
    prt_copies: int | None = None      # last job_info.prt_copies
    print_time: int | None = None      # last job_info.print_time
    error: int | None = None           # last mixed_status.error seen while waiting
    telemetry: dict = field(default_factory=dict)  # last event.big_data counters

    @property
    def completed(self) -> bool:
        """The printer demonstrably finished (a real `finished`, or idle-after-processing)."""
        return self.finished or self.idle_after_processing


class Printer:
    """Talks to one Mi Portable Photo Printer.

    cipher: a `mizink.crypto.Cipher` built from your token or a captured keystream.
    """

    def __init__(self, address: str, cipher: Cipher, verbose: bool = False,
                 port: str | None = None):
        self.address = address
        self.cipher = cipher
        self.verbose = verbose
        self.port = port
        self._sn = 0
        self._frames: list = []
        self._buf = bytearray()
        self.conn: Connection | None = None
        self.last_job_info: dict = {}    # job_info result of the most recent print
        self.last_telemetry: dict = {}   # counters from the printer's event.big_data

    # -- connection ------------------------------------------------------
    def connect(self) -> "Printer":
        self.conn = Connection(self.address, verbose=self.verbose, port=self.port)
        self.conn.open()
        return self

    def close(self) -> None:
        if self.conn:
            self.conn.close()

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # -- framing ---------------------------------------------------------
    def _drain(self):
        self._buf.extend(self.conn.read_available())
        frames, left = parse_frames(bytes(self._buf))
        self._buf = bytearray(left)
        for f in frames:
            if not f.checksum_ok:
                # A corrupt/desynced frame must never be decrypted and accepted as
                # a reply; drop it and continue with the next frame (F-16).
                if self.verbose:
                    print("!! dropped frame with bad checksum (channel", f.channel, ")")
                continue
            if f.enctype:
                f.body = self.cipher.crypt(f.body)
            self._frames.append(f)
            if self.verbose:
                print("<<", f.channel, f.msg_sn, f.body[:120])

    def _next_sn(self) -> int:
        self._sn += 1
        return self._sn

    def rpc(self, method: str, params, timeout: float = 15.0, expect_reply: bool = True):
        mid = self._next_sn()
        payload = json.dumps({"id": mid, "method": method, "params": params},
                             separators=(",", ":")).encode()
        self.conn.write(build_frame(CH_JSON, REQUEST, ENC_JSON, mid,
                                    self.cipher.crypt(payload), ENCTYPE_MIJIA))
        if not expect_reply:
            # some methods (e.g. clean_data) are fire-and-forget and never reply
            self.conn.pump(0.3)
            self._drain()
            return None
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not self.conn.is_open:
                # A read/write error already marked the link lost; fail fast instead
                # of hot-looping pump() until the timeout.
                raise PrinterError(f"link lost waiting for reply to {method!r}")
            self.conn.pump(0.03)
            self._drain()
            for f in list(self._frames):
                if f.channel == CH_JSON:
                    try:
                        j = json.loads(f.body)
                    except ValueError:
                        continue
                    if j.get("id") == mid:
                        self._frames.remove(f)
                        return j
            # pump() sleeps while idle, but never assume it did: cap the loop so a
            # future bug can not turn this into a 100% CPU spin.
            time.sleep(0.005)
        raise PrinterError(f"timeout waiting for reply to {method!r}")

    def events(self) -> list:
        """Pop any unsolicited JSON frames (e.g. print-progress events)."""
        self.conn.pump(0.0)
        self._drain()
        out = [f for f in self._frames if f.channel == CH_JSON]
        for f in out:
            self._frames.remove(f)
        decoded = []
        for f in out:
            try:
                decoded.append(json.loads(f.body))
            except ValueError:
                pass
        return decoded

    def _ingest_event(self, ev) -> None:
        """Update last_telemetry from one unsolicited event, if it is big_data."""
        if isinstance(ev, dict) and ev.get("method") == "event.big_data":
            self.last_telemetry = self._parse_telemetry(ev.get("params", {}))

    def poll_telemetry(self) -> dict:
        """Drain unsolicited events and return the latest usage counters.

        `event.big_data` is sent when a job finishes. It can arrive just after
        `job_info` already says "finished", so the print loop polls once more
        before returning; a status query drains it too (audit 4.3).
        """
        for ev in self.events():
            self._ingest_event(ev)
        return dict(self.last_telemetry)

    def _poll_telemetry_best_effort(self) -> dict:
        """poll_telemetry, but never turn a finished print into a link error."""
        try:
            return self.poll_telemetry()
        except OSError:
            return dict(self.last_telemetry)

    # -- commands --------------------------------------------------------
    def status(self, timeout: float = 15.0) -> dict:
        return _rpc_result(self.rpc("mixed_status", [], timeout=timeout),
                           "mixed_status") or {}

    def device_info(self) -> dict:
        r = _rpc_result(self.rpc("get_prop", ["device_info"]), "get_prop")
        return r[0] if isinstance(r, list) and r else {}

    def clean_data(self) -> None:
        """Reset the data channel before a job. The Mi Home app sends this before every print.

        The printer does not reply to clean_data, so we fire it and continue (waiting for a
        reply that never comes would just time out).
        """
        self.rpc("clean_data", {"delay_times": 0}, expect_reply=False)

    def job_info(self, job_id: int) -> dict:
        """Per-job status: job_state, prt_copies, transfer_time, print_time, ..."""
        r = _rpc_result(self.rpc("job_info", [job_id]), "job_info")
        return r[0] if isinstance(r, list) and r else {}

    @staticmethod
    def _parse_telemetry(params: dict) -> dict:
        """Flatten a printer `event.big_data` payload into usage counters."""
        if not isinstance(params, dict):
            params = {}
        total = params.get("total", {})
        if not isinstance(total, dict):
            total = {}
        return {
            "printed_total": total.get("printed"),
            "finished_total": total.get("finished"),
            "tmd_code": params.get("TMD_code"),
            "did": params.get("did"),
        }

    def _send_file(self, job_id: int, data: bytes, on_progress=None):
        total = math.ceil(len(data) / CHUNK)
        jid = int(job_id).to_bytes(4, "little")
        for i in range(total):
            body = self.cipher.crypt(jid + data[i * CHUNK:(i + 1) * CHUNK])
            self.conn.write(build_frame(CH_FILE, REQUEST, ENC_HEX, self._next_sn(),
                                        body, ENCTYPE_MIJIA, pkg_total=total, pkg_num=i + 1))
            self.conn.pump(0.03)
            if on_progress:
                on_progress(i + 1, total)

    def _start_job(self, file_size: int, copies: int, busy_timeout: float = 30.0) -> int:
        """Open a print job, retrying while the printer reports busy/not-ready (`-8006`).

        The native app polls print_job until the printer accepts it (e.g. right after connect
        or while a previous job is still running); we do the same with a short backoff.
        """
        end = time.monotonic() + busy_timeout
        delay = 0.5
        while True:
            r = self.rpc("print_job", {"copies": copies, "channel": 64,
                                       "job_type": 0, "file_size": file_size}, timeout=30)
            res = r.get("result")
            if isinstance(res, dict) and "job_id" in res:
                return res["job_id"]
            err = r.get("error")
            code = err.get("code") if isinstance(err, dict) else None
            if code == ERR_BUSY:
                if time.monotonic() < end:
                    self.conn.pump(delay)
                    delay = min(delay * 1.5, 3.0)
                    continue
                raise PrinterError(f"printer stayed busy for >{busy_timeout:.0f}s (error {ERR_BUSY})")
            if code is None:
                raise PrinterError(f"print_job rejected: {r!r}")
            raise PrinterError(_job_rejection_message(code))

    def print_many(self, sources, copies: int = 1, fit: str = "cover",
                   on_progress=None, on_status=None, timeout: float = 180.0) -> list:
        """Print several images in sequence, waiting for each to finish.

        Returns one `PrintOutcome` per image, in order.
        """
        sources = list(sources)
        outcomes = []
        for i, src in enumerate(sources):
            try:
                outcomes.append(self.print_image(src, copies=copies, fit=fit,
                                                 on_progress=on_progress,
                                                 on_status=on_status, wait=True,
                                                 timeout=timeout))
            except Exception as e:
                raise PrinterError(
                    f"image {i + 1}/{len(sources)} ({src}): {e} "
                    f"(printed job ids so far: {[o.job_id for o in outcomes]})"
                ) from e
        return outcomes

    def print_image(self, source, copies: int = 1, fit: str = "cover",
                    on_progress=None, on_status=None, wait: bool = True,
                    timeout: float = 180.0) -> PrintOutcome:
        """Resize `source` to 1040x1560 and print it.

        Returns a `PrintOutcome`. If `wait`, block until the job reports `finished`,
        or the printer goes idle after processing (the `idle_after_processing`
        heuristic); otherwise the outcome carries `timed_out=True`, which the caller
        must treat as "did not finish", not "printed".
        """
        jpeg = _image.prepare(source, fit=fit)
        self.clean_data()  # the native app resets the data channel before every job
        job_id = self._start_job(len(jpeg), copies)
        self._send_file(job_id, jpeg, on_progress=on_progress)
        ok = self.rpc("confirm_job", [job_id])
        if ok.get("result") != ["OK"]:
            raise PrinterError(f"confirm_job failed: {ok!r}")
        outcome = PrintOutcome(job_id=job_id)
        if not wait:
            return outcome
        end = time.monotonic() + timeout
        seen_printing = False
        while time.monotonic() < end:
            self.conn.pump(1.5)
            for ev in self.events():
                self._ingest_event(ev)
                if on_status:
                    on_status({"event": ev})
            info = self.job_info(job_id)
            if info:
                self.last_job_info = info
                outcome.job_state = info.get("job_state")
                outcome.prt_copies = info.get("prt_copies")
                outcome.print_time = info.get("print_time")
            st = self.status()
            if on_status:
                on_status(st)
            outcome.error = st.get("error")
            try:
                _check_status(st)
            except PrinterError as e:
                # Carry how far the job got (prt_copies) and the lifetime
                # counter, so the caller can account for the sheets a multi-copy
                # job already consumed before it errored on paper (F-08/4.3).
                outcome.telemetry = self._poll_telemetry_best_effort()
                if getattr(e, "outcome", None) is None:
                    e.outcome = outcome
                raise
            cat = st.get("category")
            if cat == "processing":
                seen_printing = True
            # The explicit per-job signal is authoritative; idle-after-processing is
            # only a fallback when job_info never says "finished".
            if outcome.job_state == "finished":
                outcome.finished = True
                break
            if cat == "idle" and seen_printing:
                outcome.idle_after_processing = True
                break
        outcome.telemetry = self._poll_telemetry_best_effort()
        outcome.timed_out = not outcome.completed
        return outcome
