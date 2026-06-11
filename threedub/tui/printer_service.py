"""
The single seam between the TUI and threedub.printers.

Every DaVinciMini operation blocks and opens its own connection, and a serial
device cannot be opened twice at once. PrinterService therefore owns the current
printer handler and a lock that serialises all access: long operations take the
lock for their whole duration, and the status poller *tries* the lock and simply
skips a tick if a long op holds it.
"""

import json
import logging
import os
import queue
import threading
from dataclasses import dataclass, field

from .. import detect  # noqa: F401 - register translator/slicer plugins
from .. import models, slicers
from ..bases import PrinterInterface
from ..davinci import ThreeWFile
from ..filepath import FilePath
from ..gcode import GCodeFile
from ..printers import DaVinciMini, PrinterIO
from ..translator import GCodeTranslator

assert models and slicers  # keep the side-effect imports from being stripped

log = logging.getLogger(__name__)


@dataclass
class StatusSnapshot:
    """A flat, display-ready view of an XYZStatus."""

    model: str = ""
    name: str = ""
    ip: str = ""
    state: str = ""
    state_code: "int | None" = None
    bed_temp: str = ""
    extruder_temp: str = ""
    progress_pct: "int | None" = None
    elapsed: str = ""
    estimated: str = ""
    filament: list = field(default_factory=list)
    error: str = ""


def _value(status, name):
    """Return the raw value for a status field name, or None if absent."""
    line = status.data.get(name)
    return line.value if line is not None else None


def _first(value):
    """A status value may be a scalar or a list; return a single string."""
    if isinstance(value, list):
        return str(value[0]) if value else ""
    return "" if value is None else str(value)


def _extract_ip(raw: str) -> str:
    """The printer may report the IP as a wlan JSON blob; pull the address out."""
    raw = raw.strip()
    if raw.startswith("{"):
        try:
            return json.loads(raw).get("wlan", {}).get("ip", raw)
        except (ValueError, AttributeError):
            return raw
    return raw


def snapshot_from_status(status) -> StatusSnapshot:
    """Flatten an XYZStatus into a StatusSnapshot for the dashboard."""
    snap = StatusSnapshot()
    snap.model = _first(_value(status, "model"))
    snap.name = _first(_value(status, "system_name"))
    snap.ip = _extract_ip(_first(_value(status, "ip_address")))
    snap.bed_temp = _first(_value(status, "bed_temperature"))
    snap.extruder_temp = _first(_value(status, "extruder_temps"))
    snap.error = _first(_value(status, "error_status"))

    state = _value(status, "printer_state")
    if isinstance(state, list):
        snap.state = ", ".join(str(s) for s in state)
        if state:
            try:
                snap.state_code = int(state[0])
            except (ValueError, TypeError):
                snap.state_code = None
    elif state is not None:
        snap.state = str(state)
        try:
            snap.state_code = int(state)
        except (ValueError, TypeError):
            snap.state_code = None

    job = _value(status, "job_progress")
    if isinstance(job, list) and job:
        try:
            snap.progress_pct = int(job[0])
        except (ValueError, TypeError):
            snap.progress_pct = None
        if len(job) > 1:
            snap.elapsed = str(job[1])
        if len(job) > 2:
            snap.estimated = str(job[2])

    fil = _value(status, "filament_lengths")
    if isinstance(fil, list):
        snap.filament = [str(f) for f in fil]
    elif fil:
        snap.filament = [str(fil)]
    return snap


class CalibrationAborted(Exception):
    """Raised inside a blocked confirm() when the operation is torn down."""


class TuiPrinterIO(PrinterIO):
    """
    PrinterIO that routes the interactive printer I/O to the GUI instead of
    stdin/stdout: write() to a callback, confirm() blocks on an Event a dialog
    button sets (or aborts), on_prompt fires when a confirm becomes pending.
    """

    def __init__(self, on_write=None, on_prompt=None):
        self._on_write = on_write
        self._on_prompt = on_prompt
        self._confirm = threading.Event()
        self._aborted = False
        self._commands: "queue.Queue[str | None]" = queue.Queue()

    def write(self, text: str) -> None:
        if self._on_write:
            self._on_write(text)

    def confirm(self, prompt: "str | None") -> None:
        if prompt:
            self.write(prompt + "\n")
        # Clear before signalling the UI so a fast acknowledge() can't be lost.
        self._confirm.clear()
        if self._on_prompt:
            self._on_prompt(prompt)
        self._confirm.wait()
        # abort() unblocks us to unwind the operation (e.g. dialog/app teardown)
        # instead of leaving the worker thread stuck on the Event forever.
        if self._aborted:
            raise CalibrationAborted()

    def acknowledge(self) -> None:
        """Release a thread blocked in confirm() (call from the UI)."""
        self._confirm.set()

    def abort(self) -> None:
        """Release a blocked confirm() so the operation raises and unwinds."""
        self._aborted = True
        self._confirm.set()

    def read_command(self) -> "str | None":
        return self._commands.get()

    def submit_command(self, line: "str | None") -> None:
        self._commands.put(line)


class LogPrinterIO(PrinterIO):
    """
    Routes the printer's interactive output (e.g. the wait_for_status dots
    during an eject) to the threedub logger -- and thus the dashboard log panel
    -- instead of stdout, which would otherwise be swallowed by the running TUI.
    Output is line-buffered so a "Waiting for status... reached" run becomes a
    single tidy log line.
    """

    def __init__(self):
        self._buf = ""

    def write(self, text: str) -> None:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                log.info(line.rstrip())


class PrinterService:
    """Owns the current printer handler and serialises access to it."""

    # Bound the automatic calibration waits so a non-responsive printer can't
    # hold the lock forever (the manual lower/raise steps stay un-timed).
    CAL_STEP_TIMEOUT = 180.0

    def __init__(self, device: str, model: str = "davincimini"):
        self.device = device
        self.model = model
        self._lock = threading.Lock()
        self._resolved_device = None  # cached IP once "auto" is discovered
        self.printer = self._build()

    def _build(self) -> PrinterInterface:
        # DaVinciMini is the only PrinterInterface implementation and speaks the
        # protocol for both the Mini and the Jr, so fall back to it when a model
        # has no dedicated handler (e.g. the CLI default "davincijr").
        cls = PrinterInterface.model_handler(self.model) or DaVinciMini
        return cls(self._resolved_device or self.device, io=LogPrinterIO())

    def _ensure_resolved(self) -> None:
        """
        Resolve "auto" to a concrete IP exactly once, then reuse it. Otherwise
        every status poll and every operation would fire a fresh UDP discovery
        broadcast (slow, and an extra failure point mid-operation). Must be
        called with the lock held.
        """
        if self.device == "auto" and self._resolved_device is None:
            self._resolved_device = detect.detect_mini_w()["ip_address"]
            self.printer = self._build()
            log.info("Discovered printer at %s", self._resolved_device)

    def set_device(self, device: str) -> None:
        with self._lock:
            self.device = device
            self._resolved_device = None
            self.printer = self._build()

    # -- status -------------------------------------------------------------
    def try_status_snapshot(self) -> "StatusSnapshot | None":
        """Snapshot the printer status, or None if a long op holds the lock."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            self._ensure_resolved()
            return snapshot_from_status(self.printer.status_obj())
        finally:
            self._lock.release()

    # -- long operations (hold the lock for the whole call) -----------------
    def load(self) -> None:
        with self._lock:
            self._ensure_resolved()
            self.printer.load()

    def unload(self) -> None:
        with self._lock:
            self._ensure_resolved()
            self.printer.unload()

    def unlock(self) -> None:
        with self._lock:
            self._ensure_resolved()
            self.printer.unlock_filament()

    def jog(self, command: str) -> None:
        with self._lock:
            self._ensure_resolved()
            self.printer.jog(command)

    def eject(self) -> None:
        with self._lock:
            self._ensure_resolved()
            self.printer.eject()

    def calibrate(self, io: PrinterIO, step_timeout: "float | None" = None) -> None:
        """
        Run the interactive auto-leveling sequence, routing the printer's I/O
        (status text + the two physical-step confirms) through `io` so the
        calibrate dialog can show progress and drive the Continue button. Holds
        the lock for the whole run (single connection); restores the normal
        logging I/O afterwards even on error.
        """
        if step_timeout is None:
            step_timeout = self.CAL_STEP_TIMEOUT
        with self._lock:
            self._ensure_resolved()
            previous_io = self.printer.io
            self.printer.io = io
            try:
                self.printer.calibrate(step_timeout=step_timeout)
            finally:
                self.printer.io = previous_io

    def print_file(self, path: str, progress=None) -> None:
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        # A .3w is already encrypted and uploaded as-is; a .gcode must be
        # translated for the model and encrypted first (same pipeline the CLI
        # --print path uses). Do that work outside the lock -- it's CPU/file
        # only and shouldn't hold up the status poller.
        data = None
        if FilePath(path).file_type != FilePath.XYZ3wFile:
            data = self._encode_gcode(path)
        with self._lock:
            self._ensure_resolved()
            self.printer.print_data(path, data, progress=progress)

    def _encode_gcode(self, path: str) -> bytes:
        """Translate a .gcode for the current model and return encrypted .3w bytes."""
        log.info("Translating %s for %s ...", os.path.basename(path), self.model)
        gcode = GCodeFile.from_file(path)
        GCodeTranslator(self.model, "auto").translate(gcode, filename=path)
        data = ThreeWFile(gcode).encrypt()
        log.info(
            "Encoded %s (%d bytes) ready to upload", os.path.basename(path), len(data)
        )
        return data
