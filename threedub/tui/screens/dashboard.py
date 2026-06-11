"""The desktop dashboard: live printer status panels on the blue background."""

from dataclasses import fields

from rich.text import Text
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import ProgressBar, RichLog, Static

from ..printer_service import StatusSnapshot

# 'j' status code -> short human label, from miniMover's XYZPrintStateCode enum
# (reality-boy/miniMover, miniMoverLib/xyzv3.h). The protocol has no "homed" flag.
# Note: miniMover lists 9505 as "printing in progress", but threedub's printers.py
# treats 9505 as a warm-idle state -- left as "idle (warm)" pending hardware
# confirmation, since eject waits on the idle set [(9505,0),(9511,0)].
_STATE_NAMES = {
    9500: "initializing",
    9501: "heating",
    9502: "printing",
    9503: "calibrating",
    9504: "calibration done",
    9505: "idle (warm)",
    9506: "cooling done",
    9507: "cooling end",
    9508: "ending process",
    9509: "ending process done",
    9510: "job done",
    9511: "idle",
    9512: "stopped",
    9513: "loading filament",
    9514: "unloading filament",
    9515: "auto calibrating",
    9516: "jog mode",
    9517: "fatal error",
    9520: "file check",
    9530: "loading filament",
    9531: "unloading filament",
    9532: "jog mode",
    9533: "fatal error",
    9534: "homing",
    9535: "calibrating",
    9536: "cleaning nozzle",
    9537: "get SD file",
    9538: "printing SD file",
    9539: "engrave place object",
    9540: "adjust Z-offset",
    9601: "paused",
    9602: "canceling",
    9700: "busy",
    9800: "scanner idle",
    9801: "scanner running",
}


def _state_text(snap: StatusSnapshot) -> str:
    if not snap.state:
        return "-"
    name = _STATE_NAMES.get(snap.state_code)
    return "{} ({})".format(snap.state, name) if name else snap.state


class DashboardView(Vertical):
    """Composes the status panels + log and exposes update/merge helpers."""

    def __init__(self) -> None:
        super().__init__()
        # The printer often answers a status query with only some of the fields,
        # so each poll is merged onto the last good snapshot rather than
        # replacing it -- otherwise the display flickers back to "-".
        self._last = StatusSnapshot()
        self._have_status = False
        self._link = "connecting"  # connecting | online | offline

    def compose(self):
        with Container(id="desktop"):
            with Horizontal():
                yield Static("", id="panel-printer", classes="panel")
                yield Static("", id="panel-temps", classes="panel")
            with Horizontal():
                yield Static("", id="panel-filament", classes="panel")
                with Vertical(id="panel-job", classes="panel"):
                    yield Static("", id="job-text")
                    yield ProgressBar(total=100, show_eta=False, id="job-bar")
            with Vertical(id="panel-log", classes="panel"):
                yield RichLog(
                    id="log", wrap=True, markup=False, highlight=False, max_lines=1000
                )

    def on_mount(self) -> None:
        self.query_one("#panel-printer", Static).border_title = "Printer"
        self.query_one("#panel-temps", Static).border_title = "Temperatures"
        self.query_one("#panel-filament", Static).border_title = "Filament"
        self.query_one("#panel-job", Vertical).border_title = "Job"
        self.query_one("#panel-log", Vertical).border_title = "Log"
        self._render_printer()
        for pid in ("#panel-temps", "#panel-filament", "#job-text"):
            self.query_one(pid, Static).update("-")

    def write_log(self, text: str, style: "str | None" = None) -> None:
        self.query_one("#log", RichLog).write(Text(text, style=style or ""))

    def _merge(self, snap: StatusSnapshot) -> StatusSnapshot:
        """Overlay non-empty fields of `snap` onto the last good snapshot."""
        for f in fields(StatusSnapshot):
            value = getattr(snap, f.name)
            empty = value in (None, "", [])
            if not empty:
                setattr(self._last, f.name, value)
        return self._last

    _LINK_STYLE = {
        "online": ("Online", "bold #33ff33"),
        "offline": ("Offline", "bold #ff5555"),
        "connecting": ("Connecting...", "bold #ffff55"),
    }

    def _render_printer(self) -> None:
        """Draw the Printer panel: an online/offline indicator plus last status."""
        s = self._last
        label, style = self._LINK_STYLE.get(self._link, self._LINK_STYLE["connecting"])
        text = Text()
        text.append(label, style=style)
        text.append("\n")
        text.append("State:  {}\n".format(_state_text(s)))
        text.append("Model:  {}\n".format(s.model or "-"))
        text.append("Name:   {}\n".format(s.name or "-"))
        text.append("IP:     {}".format(s.ip or "-"))
        self.query_one("#panel-printer", Static).update(text)

    def set_offline(self) -> None:
        """Flag the printer offline (keeps the last known status on screen)."""
        self._link = "offline"
        self._render_printer()

    def update_snapshot(self, snap: StatusSnapshot) -> None:
        merged = self._merge(snap)
        self._have_status = True
        self._link = "online"
        self._render_printer()
        self.query_one("#panel-temps", Static).update(
            "Bed:      {}\n"
            "Extruder: {}".format(
                merged.bed_temp or "-",
                merged.extruder_temp or "-",
            )
        )
        if merged.filament:
            fil = "\n".join(
                "Spool {}:  {}".format(i + 1, v) for i, v in enumerate(merged.filament)
            )
        else:
            fil = "-"
        self.query_one("#panel-filament", Static).update(fil)

        error = "\nError:  {}".format(merged.error) if merged.error else ""
        self.query_one("#job-text", Static).update(
            "Progress: {}%\n"
            "Elapsed:  {}\n"
            "Estimate: {}{}".format(
                "-" if merged.progress_pct is None else merged.progress_pct,
                merged.elapsed or "-",
                merged.estimated or "-",
                error,
            )
        )
        bar = self.query_one("#job-bar", ProgressBar)
        bar.update(
            total=100,
            progress=merged.progress_pct if merged.progress_pct is not None else 0,
        )

    @property
    def have_status(self) -> bool:
        return self._have_status
