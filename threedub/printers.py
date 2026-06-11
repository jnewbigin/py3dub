import json
import logging
import os
import re
import socket
import stat
import struct
import sys
import time
from datetime import datetime
from io import BytesIO
from queue import Queue
from socket import SocketIO
from socket import socket as Socket
from threading import Event, Thread
from typing import ClassVar, Literal, Optional, Protocol

import serial

from . import detect
from .bases import PrinterInterface

log = logging.getLogger(__name__)

# A printer (status, substatus) reading from the 'j' status line; substatus is
# None when the printer reports only a status field.
PrinterState = tuple[int, int | None]
# A wait/match target: a single state, or a list of acceptable states.
StatusTarget = PrinterState | list[PrinterState]


class XYZStatusLine(Protocol):
    key: ClassVar[str]

    def __init__(self, key, name, description, default=None, subvals=None):
        self.key = key
        self.name = name
        self.description = description
        self.value = default
        self.subvals = subvals
        self.subval_names = []

    @classmethod
    def parse_line(cls, line):
        parts = [s.strip() for s in line.split(":", 1)]
        if len(parts) != 2:
            raise Exception("Bad status line: {}".format(line))
        key, value = parts
        return key, value

    def parse(self, line):
        if not self.subvals:
            self.subval_names = []
            self.value = line
        else:
            nfields = line.count(",") + 1
            if isinstance(self.subvals, dict) and nfields in self.subvals:
                self.subval_names = self.subvals[nfields]
            else:
                self.subval_names = self.subvals
            self.value = line.split(",", len(self.subval_names) or None)

    def __str__(self):
        if not self.subval_names:
            return "{description}: {value}".format(**vars(self))
        else:
            s = []
            for n, obj in enumerate(self.value):
                vals = vars(self).copy()
                if n < len(self.subval_names):
                    vals["index"] = self.subval_names[n]
                else:
                    vals["index"] = n
                if vals["index"] is None:
                    continue
                vals["value"] = obj
                s.append("{description} {index}: {value}".format(**vals))
            return "\n".join(s)


class XYZStatusLine_s(XYZStatusLine):
    key: ClassVar[str] = "s"

    def parse(self, value):
        data = json.loads(value)
        self.value = data

    def __str__(self):
        lines = []
        for key, value in sorted(list(self.value.items()), key=lambda p: p[0]):
            flag = bool(value)
            if key == "sd":
                lines.append("SD Card present: {}".format(flag))
            elif key == "eh":
                lines.append("Supports Engraving: {}".format(flag))
            elif key == "dr":
                for drname, dropen in list(value.items()):
                    lines.append("Door open ({}): {}".format(drname, bool(dropen)))
            elif key == "of":
                lines.append("Allows open filament: {}".format(flag))
            elif key == "buzzer":
                lines.append("Buzzer available: {}".format(flag))
            elif key == "fm":
                lines.append("fm value (unknown): {}".format(flag))
            elif key == "fd":
                lines.append("fd value (unknown): {}".format(flag))
        return "\n".join(lines)


class XYZStatusLine_list(XYZStatusLine):
    key: ClassVar[str] = ""

    def parse(self, value):
        parts = value.split(",")
        if parts[0] == "1":
            self.value = parts[1]
            self.subval_names = []
        else:
            self.value = parts
            self.subval_names = list(range(1, len(parts) + 1))


class XYZStatusLine_t(XYZStatusLine_list):
    key: ClassVar[str] = "t"


class XYZStatusLine_w(XYZStatusLine_list):
    key: ClassVar[str] = "w"


class XYZStatusLine_X(XYZStatusLine_list):
    key: ClassVar[str] = "X"


class XYZStatusLine_f(XYZStatusLine_list):
    key: ClassVar[str] = "f"


class XYZStatus(object):
    Keys = {
        "4": ("ip_address", "IP Address", None),
        "b": ("bed_temperature", "Bed temperature", None),
        "c": ("autolevel", "Auto-leveling data", None),
        "d": (
            "job_progress",
            "Job progress",
            None,
            ["percentage", "elapsed time", "estimated time"],
        ),
        "e": ("error_status", "Error status", None),
        "f": ("filament_lengths", "Remaining filament", [], ["color 1", "color 2"]),
        "i": ("serial_number", "Serial number", None),
        "j": (
            "printer_state",
            "Printer status",
            [],
            {
                1: ["status"],
                2: ["status", "substatus"],
            },
        ),
        "L": (
            "lifetimes",
            "Life left",
            [],
            {
                3: [None, "machine life", "extruder life"],
                4: [None, "machine life", "extruder life", "last updated"],
            },
        ),
        "n": (
            "system_name",
            "System name",
            [],
        ),
        "o": (
            "attributes",
            "System Attribute",
            [],
            [
                "package size (/1024)",
                "t (unknown)",
                "c (unknown)",
                "auto leveling (+/-)",
            ],
        ),
        "p": ("model", "Model name", None),
        "s": ("status_flags", "Status flag", []),
        "t": ("extruder_temps", "Extruder temperature", []),
        "v": (
            "os_version",
            "Versions",
            None,
            {
                1: ["firmware version"],
                3: ["os version", "app version", "engine version"],
            },
        ),
        "V": ("Version", "Version", None),
        "w": ("filament_serials", "Filament serial number", []),
        "h": ("pla_enabled", "PLA enabled", None),
        "k": ("needs_calibration", "Needs calibration (for material type?)", None),
        "W": ("wifi_settings", "Wifi settings", {}),
        "X": ("nozzle_data", "Nozzle information", []),
        "m": ("m_unknown", "m", None),
        "l": ("language", "Language", None),
        "z": ("z_value", "Z", None),
    }

    def __init__(self):
        self.data = {}
        self.instances = {}
        # Set up lookup dictionary of handlers for each key
        classes = XYZStatusLine.__subclasses__()
        subclss = []
        while classes:
            cls = classes.pop(0)
            subclss.append(cls)
            classes.extend(cls.__subclasses__())
        for key, data in list(self.Keys.items()):
            for c in subclss:
                # print "Checking {} for {}".format(c, key)
                if c.key == key:
                    # print "Selected {}".format(c)
                    subcls = c
                    break
            else:
                subcls = XYZStatusLine
            inst = subcls(key, *data)
            self.instances[key] = inst

    def parse(self, data):
        for line in BytesIO(data.encode()).readlines():
            line = line.decode("utf-8").strip()
            if not line or line == "$":
                continue
            log.debug("Parsing line: {}".format(line))
            key, value = XYZStatusLine.parse_line(line)
            if not key in self.instances:
                log.warning("Unknown status line: {}".format(key))
                continue
            inst = self.instances[key]
            inst.parse(value)
            self.data[inst.name] = self.instances[key]

    def __str__(self):
        lines = []
        for key, status in list(self.data.items()):
            lines.append(str(status))
        return "\n".join(lines)


class ConnectionError(Exception):
    pass


class PrinterError(Exception):
    pass


class PrinterIO:
    """
    Pluggable I/O for the interactive printer operations (status dots, console,
    and the calibration "press Enter" prompts). The default implementation uses
    stdin/stdout, so the command-line behaviour is unchanged. A GUI can subclass
    this to route output to a widget and back the confirmations with its own
    event mechanism.
    """

    def write(self, text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()

    def confirm(self, prompt: str | None) -> None:
        """Block until the operator acknowledges a physical step."""
        if prompt:
            print(prompt)
        sys.stdin.readline()

    def read_command(self) -> str | None:
        """Return the next console input line, or None to quit."""
        return input("")


class NetworkConnection(Thread):
    def __init__(self, device: str, callback=None, drain=False):
        super(NetworkConnection, self).__init__()
        self.hostname = device
        self.socket: Optional[Socket] = None
        self.fd: SocketIO | Literal[False] = False
        self._inq = Queue()
        self.callback = callback
        self._drain = drain
        self.event = Event()

        if self.hostname == "auto":
            self.detect()

    def __enter__(self):
        self.open()
        if self._drain:
            self.drain()
        return self

    def __exit__(self, exc, msg, tb):
        if exc:
            log.error("Exiting with exception: {} {}".format(exc, msg))
        self.close()

    def run(self):
        log.debug("Starting reader thread")
        try:
            while not self.event.is_set() and self.ser.isOpen():
                log.debug("checking...")
                avail = self.ser.inWaiting()
                log.debug("{} bytes available".format(avail))
                if not avail:
                    log.debug("Sleeping")
                    self.event.wait(0.1)
                else:
                    line = None
                    buf = ""
                    while avail and self.ser.isOpen():
                        log.debug("{} bytes avail".format(avail))
                        try:
                            buf += self.ser.read(avail)
                            log.debug("serial readline gave us: {!r}".format(line))
                            while "\n" in buf:
                                pos = buf.index("\n") + 1
                                avail -= pos
                                line = buf[:pos]
                                buf = buf[pos:]
                                log.debug("got line {!r}".format(line))
                                if callable(self.callback):
                                    log.debug("calling callback")
                                    self.callback(line)
                                else:
                                    log.debug("putting {}".format(line))
                                    self._inq.put(line)
                        except Exception as e:
                            log.debug("Serial read failed")
                            line = ""
            log.debug(
                "Exited. Network: {}, Event: {}".format(
                    self.ser.isOpen(), self.event.is_set()
                )
            )
        except Exception as e:
            log.exception("Failed to read from network device")

    def detect(self):
        # Use UDP broadcast to find the printer
        try:
            data = detect.detect_mini_w()
            self.hostname = data["ip_address"]
        except:
            print("Unable to auto detect")
            raise

    # Bound network waits so a busy/unreachable printer can't hang a caller
    # forever (e.g. a status query mid-home that never sends its terminator).
    CONNECT_TIMEOUT = 10.0
    IO_TIMEOUT = 30.0

    def open(self):
        if self.socket:
            self.socket.close()
        self.socket = Socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.settimeout(self.CONNECT_TIMEOUT)
        self.socket.connect((self.hostname, 9100))
        # Looser timeout for reads/writes once connected; readlines() will raise
        # socket.timeout rather than block forever if the printer goes quiet.
        self.socket.settimeout(self.IO_TIMEOUT)
        self.fd = self.socket.makefile()

    def close(self):
        log.debug("Close called")
        if self.fd:
            self.fd.close()
            self.fd = False
        if self.socket:
            self.socket.close()
            self.socket = False

    def drain(self):
        log.debug("Drain...")
        line = None
        while line is None or line:
            line = self.readline()

    def clear(self):
        log.debug("Clearing buffer")
        data = None
        while data is None or data:
            data = self.drain()
            if data:
                log.debug("Cleared line {!r}".format(data))

    def dumpformat(self, string):
        if len(string) > 32:
            # out = self.hexformat(string[:16]) + "..." + self.hexformat(string[-16:])
            out = "{!r}".format(string[:16] + "..." + string[-16:])
        else:
            out = repr(string)
        return out

    def write(self, data: bytes):
        if self.socket:
            log.debug(">>> {} bytes".format(len(data)))
            if isinstance(data, bytes):
                self.socket.sendall(data)
            else:
                self.socket.sendall(data.encode())
        else:
            raise ConnectionError("Not connected to printer via network")

    def writeline(self, data: str):
        payload = data + "\n"
        self.write(payload.encode("utf-8"))

    def readline(self):
        return self.fd.readline()

    def wait_for_ok(self, expect="ok"):
        log.debug("waiting for ok")
        resp = self.socket.makefile().readline()
        if not resp or resp.strip() != "ok":
            raise Exception("Expected token not found: {}".format(expect))

    def readlines(self, expect=None):
        buf = ""
        line = None
        while line is None or line:
            line = self.readline()
            log.debug("read line {!r}...".format(line))
            if line:
                buf += line
                log.debug("buf is now {!r}".format(buf))
                if line.strip() == expect:
                    log.debug("Token found")
                    break
                elif line.strip() == "E0":
                    return buf
        return buf


class SerialConnection(Thread):
    def __init__(self, device, callback=None, drain=False):
        super(SerialConnection, self).__init__()
        self.device = device
        self._drain = drain
        self.ser = None
        self._inq = Queue()
        self.callback = callback
        self.event = Event()
        self.can_send = True

    def __enter__(self):
        self.open()
        if self._drain:
            self.drain()
        return self

    def __exit__(self, exc, msg, tb):
        if exc:
            log.error("Exiting with exception: {} {}".format(exc, msg))
        self.close()

    def run(self):
        log.debug("Starting reader thread")
        try:
            while not self.event.is_set() and self.ser.isOpen():
                log.debug("checking...")
                avail = self.ser.inWaiting()
                log.debug("{} bytes available".format(avail))
                if not avail:
                    log.debug("Sleeping")
                    self.event.wait(0.1)
                else:
                    line = None
                    buf = ""
                    while avail and self.ser.isOpen():
                        log.debug("{} bytes avail".format(avail))
                        try:
                            buf += self.ser.read(avail)
                            log.debug("serial readline gave us: {!r}".format(line))
                            while "\n" in buf:
                                pos = buf.index("\n") + 1
                                avail -= pos
                                line = buf[:pos]
                                buf = buf[pos:]
                                log.debug("got line {!r}".format(line))
                                if callable(self.callback):
                                    log.debug("calling callback")
                                    self.callback(line)
                                else:
                                    log.debug("putting {}".format(line))
                                    self._inq.put(line)
                        except Exception as e:
                            log.debug("Serial read failed")
                            line = ""
            log.debug(
                "Exited. Serial: {}, Event: {}".format(
                    self.ser.isOpen(), self.event.is_set()
                )
            )
        except Exception as e:
            log.exception("Failed to read from serial device")

    def open(self):
        if self.ser:
            self.ser.close()
        if not os.path.exists(self.device):
            raise ConnectionError("Device {} not found".format(self.device))
        elif not stat.S_ISCHR(os.stat(self.device).st_mode):
            raise ConnectionError("Not a serial device: {}".format(self.device))
        self.ser = serial.Serial(
            port=self.device,
            baudrate=115200,
            timeout=2,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            bytesize=serial.EIGHTBITS,
        )
        if not self.ser.isOpen():
            raise PrinterError("Serial connection to {} failed".format(self.device))
        # self.start()

    def close(self):
        log.debug("Close called")
        self.event.set()
        if self.ser and self.ser.isOpen():
            self.ser.close()

    def drain(self):
        log.debug("Drain...")
        line = None
        while line is None or line:
            line = self.ser.readline()

    def clear(self):
        log.debug("Clearing buffer")
        data = None
        while data is None or data:
            data = self.drain()
            if data:
                log.debug("Cleared line {!r}".format(data))

    def dumpformat(self, string):
        if len(string) > 32:
            # out = self.hexformat(string[:16]) + "..." + self.hexformat(string[-16:])
            out = "{!r}".format(string[:16] + "..." + string[-16:])
        else:
            out = repr(string)
        return out

    def write(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        log.debug(">>> {} bytes".format(len(data)))
        self.ser.write(data)
        self.ser.flush()

    def writeline(self, data: str):
        self.write(data + "\n")

    def readline(self):
        line = self.ser.readline()
        if isinstance(line, bytes):
            line = line.decode("utf-8", "replace")
        return line

    def wait_for_ok(self, expect="ok"):
        log.debug("waiting for ok")
        resp = self.readlines(expect=expect)
        if not resp or resp.strip() != "ok":
            raise Exception("Expected token not found: {}".format(expect))

    def readlines(self, expect=None):
        buf = ""
        line = None
        while line is None or line:
            line = self.readline()
            log.debug("read line {!r}...".format(line))
            if line:
                buf += line
                log.debug("buf is now {!r}".format(buf))
                if line.strip() == expect:
                    log.debug("Token found")
                    break
                elif line.strip() == "E0":
                    return buf
        return buf


class DaVinciMini(PrinterInterface):
    name = "davincimini"
    QueryCmd = "XYZv3/query={}"
    ActionCmd = "XYZv3/action={}"
    ConfigCmd = "XYZv3/config={}"
    UploadCmd = "XYZv3/upload={filename},{size}{option}"
    FirmwareCmd = "XYZv3/firmware={filename},{size}"
    SaveToSD = ",SaveToSD"
    UploadDidFinishCmd = "XYZv3/uploadDidFinish"
    PauseCmd = "M84 P"
    NozzleCleanCmd = "XYZv3/action=cleannozzle:new"
    NozzleCleanCancelCmd = "XYZv3/action=cleannozzle:cancel"
    ResumeCmd = "M84 R"
    CancelCmd = "M84"

    # Calibration phase targets read from the 'j' status line (status 9535 is
    # calibration mode). A target is a (status, substatus) tuple, or a list of
    # such tuples (any match wins); substatus None matches any. Substatus
    # meanings are from david.tucker's protocol notes:
    #   40 begin calibration   41 ask to lower detector
    #   43 calibrating         44 ask to raise detector (mesh data ready)
    # The two "ask to lower/raise detector" steps are physical actions the
    # status can't observe, so they stay manual confirmations in calibrate().
    #
    # Idle is reported as 9505 (extruder warm) or 9511 (cold), substatus 0.
    IDLE: list[PrinterState] = [(9505, 0), (9511, 0)]
    CAL_READY = IDLE  # idle, ready to start (before calibratejr:new)
    CAL_BUSY = (9535, None)  # calibration already in progress (any substatus)
    CAL_LOWER = (9535, 41)  # ask to lower the detector, then send detectorok
    CAL_RAISE = (9535, 44)  # ask to raise the detector; mesh data is ready
    CAL_DONE = IDLE  # after :release, back to idle
    # There is no calibratejr:cancel; sending :release before the sequence has
    # completed locks the printer here, and only a power cycle clears it.
    CAL_LOCKED = (9535, 48)

    def __init__(self, device="/dev/ttyACM0", io: "PrinterIO | None" = None):
        self.device = device
        self.io = io or PrinterIO()

    def hexformat(self, string):
        out = "".join("{:x}".format(ord(x)) for x in string)
        return out

    def _console_print(self, line):
        self.io.write(line)

    def connect(self, callback=None):
        if self.device[0] == "/":
            return SerialConnection(self.device, callback, drain=True)
        else:
            return NetworkConnection(self.device, callback)

    def console(self):
        with self.connect(self._console_print) as h:
            self.io.write(
                "Starting direct console to {}. '.quit' to exit\n".format(self.device)
            )
            while True:
                line = self.io.read_command()
                if line is None or line.strip() == ".quit":
                    break
                if line.startswith("\\"):
                    line = line.strip()[1:]
                    h.write(line)
                elif line.startswith("."):
                    line = line.strip()[1:]
                    h.write(line + "\r\n")
                else:
                    h.writeline(line.strip())
                self.io.write(self.read_response(h) + "\n")

    def parse_status(self, string, raw):
        if not raw:
            status = XYZStatus()
            status.parse(string)
            return str(status)
        else:
            return string

    def status_obj(self) -> "XYZStatus":
        """Query the printer and return the parsed XYZStatus object."""
        raw = self.query_cmd("a", expect="$")
        status = XYZStatus()
        status.parse(raw)
        return status

    def printer_state(self) -> PrinterState | None:
        """
        Return the (status, substatus) integers from the 'j' status line, or
        None if the printer didn't report it. substatus is None when only a
        single field is present.
        """
        line = self.status_obj().data.get("printer_state")
        if line is None:
            return None
        value = line.value
        try:
            if isinstance(value, list):
                status = int(value[0])
                substatus = int(value[1]) if len(value) > 1 else None
            else:
                status = int(value)
                substatus = None
        except (ValueError, IndexError, TypeError):
            return None
        return (status, substatus)

    def status(self, raw: bool = False) -> str:
        if raw:
            return self.query_cmd("a", expect="$")
        return str(self.status_obj())

    def action_cmd(self, action):
        with self.connect() as conn:
            return self.generic_cmd(conn, self.ActionCmd, action)

    def generic_cmd(self, conn, template, value):
        cmd = template.format(value)
        return self.bare_cmd(conn, cmd)

    def bare_cmd(self, conn, cmd):
        conn.writeline(cmd)

    def read_response(self, conn, expect=None):
        log.debug("Reading response...")
        return conn.readlines(expect=expect)

    def query_cmd(self, code, expect=None):
        with self.connect() as conn:
            self.generic_cmd(conn, self.QueryCmd, code)
            return self.read_response(conn, expect)

    def config_cmd(self, value):
        with self.connect() as conn:
            return self.generic_cmd(conn, self.ConfigCmd, value)

    def pause(self):
        with self.connect() as conn:
            conn.writeline(self.PauseCmd)

    def resume(self):
        with self.connect() as conn:
            conn.writeline(self.ResumeCmd)

    def cancel(self):
        with self.connect() as conn:
            conn.writeline(self.CancelCmd)

    def clean_nozzle(self):
        with self.connect() as conn:
            conn.writeline(self.NozzleCleanCmd)
            self.io.confirm("Nozzle cleaning started. Press Enter to stop")
            conn.writeline(self.NozzleCleanCancelCmd)

    def _print_reader(self, line):
        if not line.strip().startswith("ok"):
            self._print_continue = True

    def unlock_filament(self):
        self.config_cmd("pda:[1591]")
        self.config_cmd("pdb:[4387]")
        self.config_cmd("pdc:[7264]")
        self.config_cmd("pde:[8046]")

    def jog(self, jog):
        pattern = r"^(?P<axis>[x-z])(?P<direction>[-+])(?P<distance>[0-9]+)$"
        match = re.match(pattern, jog)
        if jog == "home":
            self.action_cmd(jog)
        elif match:
            json = 'jog:{{"axis":"{}","dir":"{}","len":"{}"}}'.format(
                match.group("axis"), match.group("direction"), match.group("distance")
            )
            log.debug("Jog command {}".format(json))
            self.action_cmd(json)
        else:
            raise Exception("Invalid jog command: {}".format(jog))

    # Eject sequence (from the eject shell script): walk the bed/head out so a
    # print can be removed. Each jog must finish before the next is sent.
    EJECT_MOVES = ["y+200", "x-150", "x+75", "z+150"]
    EJECT_IDLE: StatusTarget = (9511, None)
    EJECT_TIMEOUT = 240.0  # max wait for a single move to finish
    EJECT_START_TIMEOUT = 15.0  # max wait for a move to begin
    EJECT_POLL_INTERVAL = 2.0

    def eject(self) -> None:
        log.info("Eject: starting")
        # Begin from a known idle state.
        self.wait_for_status(
            self.EJECT_IDLE,
            interval=self.EJECT_POLL_INTERVAL,
            timeout=self.EJECT_TIMEOUT,
        )
        for move in self.EJECT_MOVES:
            log.info("Eject: jog %s", move)
            self.jog(move)
            self._wait_for_move_complete()
        log.info("Eject: complete")

    def _wait_for_move_complete(self) -> None:
        """
        Block until a jog has finished, so the next jog is never sent mid-move.

        The printer keeps reporting idle for a moment after accepting a jog, so
        a plain "wait for idle" would return immediately and fire the next jog
        too soon. Instead: first wait for the printer to *leave* idle (the move
        actually started), then wait for it to *return* to idle (the move
        finished). If motion is never observed within EJECT_START_TIMEOUT the
        move was too brief to catch, so just proceed to the idle wait.
        """
        interval = self.EJECT_POLL_INTERVAL
        self.io.write("Waiting for move to start")
        start = time.time()
        last = None
        while time.time() - start < self.EJECT_START_TIMEOUT:
            state = self.printer_state()
            last = self._log_state(last, state)
            if state is not None and not self._state_matches(state, self.EJECT_IDLE):
                self.io.write(" moving\n")
                break
            self.io.write(".")
            time.sleep(interval)
        else:
            self.io.write(" (no motion observed)\n")
        self.wait_for_status(
            self.EJECT_IDLE, interval=interval, timeout=self.EJECT_TIMEOUT
        )

    def load(self):
        self.action_cmd("load:new")

    def unload(self):
        self.action_cmd("unload:new")

    def _log_state(
        self, last: PrinterState | None, state: PrinterState | None
    ) -> PrinterState | None:
        """Log a printer_state transition (with a timestamp) and return state."""
        if state != last:
            log.info(
                "[{}] printer_state: {!r} -> {!r}".format(
                    datetime.now().isoformat(timespec="seconds"), last, state
                )
            )
        return state

    def _state_matches(self, state: PrinterState | None, target: StatusTarget) -> bool:
        """
        Does state match target? target is a (status, substatus) tuple, or a
        list of such tuples (any match wins). A substatus of None matches any.
        """
        if state is None:
            return False
        targets = [target] if isinstance(target, tuple) else target
        for status, substatus in targets:
            if state[0] == status and (substatus is None or state[1] == substatus):
                return True
        return False

    def wait_for_status(
        self,
        target: StatusTarget,
        interval: float = 2.0,
        timeout: float | None = None,
    ) -> PrinterState:
        """
        Poll the printer state until it matches target, printing a dot per poll
        and logging every transition. target is a (status, substatus) tuple or a
        list of such tuples (see _state_matches). With timeout=None it polls
        forever (matching the shell wait_status helper); otherwise it raises
        PrinterError after `timeout` seconds. Returns the reached state.
        """
        self.io.write("Waiting for status {}".format(target))
        last = None
        start = time.time()
        while True:
            state = self.printer_state()
            last = self._log_state(last, state)
            if self._state_matches(state, target):
                assert state is not None  # _state_matches is False for None
                self.io.write(" reached\n")
                return state
            if timeout is not None and time.time() - start > timeout:
                self.io.write(" timeout\n")
                raise PrinterError("Timed out waiting for status {}".format(target))
            self.io.write(".")
            time.sleep(interval)

    def _poll_loop(self, stop: Event, interval: float) -> None:
        """Background poller: log status transitions until stop is set."""
        last = None
        while not stop.is_set():
            try:
                state = self.printer_state()
            except Exception as e:
                log.debug("Status poll failed: {}".format(e))
                state = None
            last = self._log_state(last, state)
            stop.wait(interval)

    def _manual_wait(self, prompt: str | None, interval: float = 2.0) -> None:
        """
        Wait for the user to press Enter, logging live status transitions in the
        background. Used for the one physical step the status can't report (the
        calibration sensor being lowered).
        """
        stop = Event()
        poller = Thread(target=self._poll_loop, args=(stop, interval), daemon=True)
        poller.start()
        try:
            self.io.confirm(prompt)
        finally:
            stop.set()
            poller.join(timeout=interval + 1)

    def _read_state(
        self, attempts: int = 5, interval: float = 1.0
    ) -> PrinterState | None:
        """
        Read printer_state, retrying until the printer actually reports it. A
        single status query right after connecting often returns no 'j' line
        (None), which must not be mistaken for idle when deciding what to do.
        """
        for _ in range(attempts):
            state = self.printer_state()
            if state is not None:
                return state
            time.sleep(interval)
        return None

    def calibrate(self, step_timeout: float | None = None) -> None:
        # Calibration has no cancel command -- the only way out of a running
        # calibration is to finish the sequence (or power-cycle). So if one is
        # already in progress we resume it from wherever it is rather than start
        # a new one (sending calibratejr:release out of sequence locks the
        # printer at 9535,48, which only a power cycle clears).
        #
        # step_timeout bounds the *automatic* waits (so a GUI caller isn't stuck
        # forever); the two manual "lower/raise the sensor" steps stay un-timed.
        # step_timeout=None keeps the CLI's forever-wait behaviour.
        state = self._read_state()
        sub = (
            state[1]
            if state is not None and self._state_matches(state, self.CAL_BUSY)
            else None
        )

        if sub is not None and sub in (45, 46, 47, 48, 49):
            raise PrinterError(
                "Printer is stuck in calibration state {!r}. Calibration has no "
                "software cancel; power-cycle the printer and run -K again.".format(
                    state
                )
            )

        if sub is None:
            # Idle: start a fresh calibration.
            self.wait_for_status(self.CAL_READY, timeout=step_timeout)
            self.action_cmd("calibratejr:new")
        else:
            log.info("Calibration already in progress {!r}; resuming".format(state))

        # Lower-detector step (substatus 41). Skip it when resuming past the
        # point where detectorok was already sent (substatus 42+ = calibrating).
        if sub is None or sub <= 41:
            self.wait_for_status(self.CAL_LOWER, timeout=step_timeout)
            self._manual_wait(
                "Press button 1 on the DaVinci Mini extruder to lower the "
                "calibration sensor, then press Enter"
            )
            self.action_cmd("calibratejr:detectorok")

        # Calibrating runs automatically; wait for "ask to raise detector" (44).
        self.wait_for_status(self.CAL_RAISE, timeout=step_timeout)
        self._manual_wait("Raise the calibration sensor, then press Enter")

        with self.connect() as conn:
            conn.writeline("XYZv3/action=calibratejr:getdata")
            data = self.read_response(conn, "$")
        self.io.write(str(data) + "\n")
        self.action_cmd("calibratejr:release")
        self.wait_for_status(self.CAL_DONE, timeout=step_timeout)

    def write_firmware(self, filename):
        """
        Print the given data or file.
        """
        print("Firmware update disabled - highly experimental!")
        return

    def print_data(self, filename, data=None, savetosd=False, progress=None):
        """
        Print the given data or file.

        If a `progress` callable is given it is invoked as progress(done, total)
        after each uploaded chunk (and once more when the upload finishes) so a
        caller can drive a progress bar. The CLI passes nothing and is unaffected.
        """
        if not data and os.path.exists(filename):
            with open(filename, "rb") as f:
                data = f.read()
                size = os.fstat(f.fileno()).st_size
        else:
            size = len(data)
        # The firmware auto-prints an upload named "temp.gcode" (matching
        # miniMover/XYZware); a different name uploads but does not start.
        upload_name = "temp.gcode"
        # Start upload
        with self.connect() as conn:
            opts = ""
            if savetosd:
                opts = self.SaveToSD
            cmd = self.UploadCmd.format(filename=upload_name, size=size, option=opts)
            conn.writeline(cmd)
            conn.wait_for_ok()
            # Send file data, one block at a time. Each block is:
            #   <int32 block number><int32 block length><data><int32 0>
            # The length must be the ACTUAL bytes in this block -- the final
            # block is short, and declaring a full block size corrupts the file.
            blocksize = 8192
            chunks = (len(data) + blocksize - 1) // blocksize
            for n in range(0, chunks):
                log.debug("Sending file chunk {}/{}".format(n, chunks))
                block = data[blocksize * n : blocksize * n + blocksize]
                chunk = (
                    struct.pack(">l", n)
                    + struct.pack(">l", len(block))
                    + block
                    + b"\x00\x00\x00\x00"
                )
                conn.write(chunk)
                # Expect "ok\n"
                conn.wait_for_ok()
                if progress:
                    progress(n + 1, chunks)

            # Send finish; expect no response
            conn.write(self.UploadDidFinishCmd)
            if progress:
                progress(chunks, chunks)
