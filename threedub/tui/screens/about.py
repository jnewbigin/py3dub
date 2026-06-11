"""The Help > About box (Turbo Pascal style: narrow, centred, OK button)."""

from textual.containers import Horizontal
from textual.widgets import Button, Static

from ..widgets import TvDialog


class AboutDialog(TvDialog):
    dialog_title = "About"

    def dialog_body(self):
        yield Static("threedub", classes="about-title")
        yield Static(
            "Version 0.1\n\n" "A tool for XYZprinting\n" "Da Vinci 3D printers",
            classes="about-text",
        )
        with Horizontal(classes="dialog-buttons about-buttons"):
            yield Button("OK", id="ok")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)
