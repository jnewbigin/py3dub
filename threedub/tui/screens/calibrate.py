"""Auto-leveling (calibration) dialog: drives the interactive calibrate sequence."""

from textual.containers import Horizontal
from textual.widgets import Button, RichLog, Static

from ..messages import CalibrateFinished, CalibrateOutput, CalibratePrompt
from ..printer_service import TuiPrinterIO
from ..widgets import TvDialog

READY_TEXT = (
    "Clear the print bed and remove any finished print.\n"
    "The print head will move. Press Start to begin auto-leveling."
)


class CalibrateDialog(TvDialog):
    """
    Runs DaVinciMini.calibrate() in a worker, surfacing its two physical-step
    confirmations ("lower the sensor", "raise the sensor") as a Continue button.

    Calibration has no software cancel, so Close/Escape are refused while a run
    is active -- otherwise dismissing would strand the worker (blocked on the
    confirm Event) holding the printer lock forever.
    """

    dialog_title = "Calibrate (auto-leveling)"

    def __init__(self) -> None:
        super().__init__()
        self._io: "TuiPrinterIO | None" = None
        self._state = "ready"
        self._linebuf = ""

    def dialog_body(self):
        yield Static(READY_TEXT, id="cal-instruction")
        yield RichLog(
            id="cal-log", wrap=True, markup=False, highlight=False, max_lines=500
        )
        with Horizontal(classes="dialog-buttons"):
            yield Button("Start", id="cal-start")
            yield Button("Continue", id="cal-continue")
            yield Button("Close", id="cal-close")

    def on_mount(self) -> None:
        self._set_state("ready")

    # -- state machine ------------------------------------------------------
    def _set_state(self, state: str) -> None:
        self._state = state
        wanted = {
            "cal-start": state == "ready",
            "cal-continue": state == "awaiting_confirm",
            "cal-close": state in ("ready", "done", "error"),
        }
        for bid, enabled in wanted.items():
            buttons = list(self.query("#" + bid))
            if buttons:
                buttons[0].disabled = not enabled

    def _instruction(self, text: str) -> None:
        items = list(self.query("#cal-instruction"))
        if items:
            items[0].update(text)

    # -- buttons ------------------------------------------------------------
    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cal-close":
            self.action_cancel()
        elif event.button.id == "cal-continue":
            if self._io is not None:
                self._io.acknowledge()
            self._set_state("running")
        elif event.button.id == "cal-start":
            self._io = TuiPrinterIO(
                on_write=lambda t: self.post_message(CalibrateOutput(t)),
                on_prompt=lambda p: self.post_message(CalibratePrompt(p)),
            )
            self._instruction("Calibrating...")
            self._set_state("running")
            self.run_worker(
                self._do_calibrate, thread=True, exclusive=True, group="calibrate"
            )

    def on_unmount(self) -> None:
        # If the dialog is torn down (e.g. app quit) while a step is blocked on
        # confirm(), abort it so the worker unwinds instead of hanging forever.
        if self._io is not None:
            self._io.abort()

    def action_cancel(self) -> None:
        # No command is ever sent on cancel. Refuse while a run is active so the
        # worker is never stranded holding the lock.
        if self._state in ("running", "awaiting_confirm"):
            self.app.bell()
            return
        if self._io is not None:
            self._io.acknowledge()  # defensive; harmless if already consumed
        self.dismiss(None)

    # -- worker -------------------------------------------------------------
    def _do_calibrate(self) -> None:
        try:
            self.app.service.calibrate(self._io)
            self.post_message(CalibrateFinished(None))
        except Exception as e:  # noqa: BLE001 - report any failure to the UI
            self.post_message(CalibrateFinished(str(e)))

    # -- messages (main thread) --------------------------------------------
    def on_calibrate_output(self, msg: CalibrateOutput) -> None:
        msg.stop()
        logs = list(self.query("#cal-log"))
        if not logs:
            return
        self._linebuf += msg.text
        while "\n" in self._linebuf:
            line, self._linebuf = self._linebuf.split("\n", 1)
            logs[0].write(line)

    def on_calibrate_prompt(self, msg: CalibratePrompt) -> None:
        msg.stop()
        self._set_state("awaiting_confirm")
        if msg.prompt:
            self._instruction(msg.prompt.replace("press Enter", "press Continue"))

    def on_calibrate_finished(self, msg: CalibrateFinished) -> None:
        msg.stop()
        if msg.error:
            self._set_state("error")
            self._instruction("Calibration failed:\n{}".format(msg.error))
            self.app.notify(
                "Calibration failed: {}".format(msg.error), severity="error"
            )
        else:
            self._set_state("done")
            self._instruction("Calibration complete.")
            self.app.notify("Calibration complete")
