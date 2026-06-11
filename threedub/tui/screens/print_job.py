"""Confirm + upload a chosen print file, showing the upload progress."""

from textual.containers import Horizontal
from textual.widgets import Button, Label, ProgressBar, Static

from ..messages import OpFailed, OpFinished, UploadProgress
from ..widgets import TvDialog


class PrintDialog(TvDialog):
    """
    Shows the file picked by the file dialog and uploads it on Print. The upload
    runs in a worker thread; print_data's progress callback drives the progress
    bar via posted UploadProgress messages.
    """

    dialog_title = "Print"

    def __init__(self, path: str) -> None:
        super().__init__()
        self._path = path

    def dialog_body(self):
        yield Label("Print this file:")
        yield Static(self._path, id="path-display")
        yield ProgressBar(total=100, show_eta=False, id="up-bar")
        with Horizontal(classes="dialog-buttons"):
            yield Button("Print", id="print")
            yield Button("Close", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        # Print
        self.query_one("#print", Button).disabled = True
        self.run_worker(self._do_print, thread=True, exclusive=True, group="print")

    def _do_print(self) -> None:
        try:
            self.app.service.print_file(self._path, progress=self._on_progress)
            self.post_message(OpFinished("print", self._path))
        except Exception as e:  # noqa: BLE001 - report any failure to the UI
            self.post_message(OpFailed("print", str(e)))

    def _on_progress(self, done: int, total: int) -> None:
        self.post_message(UploadProgress(done, total))

    def on_upload_progress(self, msg: UploadProgress) -> None:
        msg.stop()
        bars = list(self.query("#up-bar"))
        if not bars:
            return  # dialog already dismissed; ignore a late progress message
        pct = int(msg.done / msg.total * 100) if msg.total else 0
        bars[0].update(total=100, progress=pct)

    def on_op_finished(self, msg: OpFinished) -> None:
        msg.stop()
        self.app.notify("Print upload complete")
        self.dismiss(None)

    def on_op_failed(self, msg: OpFailed) -> None:
        msg.stop()
        self.app.notify("Print failed: {}".format(msg.error), severity="error")
        buttons = list(self.query("#print"))
        if buttons:
            buttons[0].disabled = False
