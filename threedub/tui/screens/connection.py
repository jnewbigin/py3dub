"""Pick the printer device: a serial path, a hostname/IP, or 'auto'."""

from textual.containers import Horizontal
from textual.widgets import Button, Input, Static

from ..widgets import TvDialog


class ConnectionDialog(TvDialog):
    """Dismisses with the chosen device string, or None if cancelled."""

    dialog_title = "Connection"

    def __init__(self, device: str) -> None:
        super().__init__()
        self._device = device

    def dialog_body(self):
        yield Static(
            "Device (serial path like /dev/ttyACM0,\n"
            "a hostname/IP, or 'auto' to discover):"
        )
        yield Input(value=self._device, id="device")
        with Horizontal(classes="dialog-buttons"):
            yield Button("OK", id="ok")
            yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss(self.query_one("#device", Input).value.strip())
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())
