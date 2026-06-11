"""Manual axis jogging: move X / Y / Z by a step, or home all axes."""

from textual.containers import Horizontal
from textual.widgets import Button, Input, Label, Static

from ..widgets import TvDialog

# (button label, id suffix, jog command builder) per axis direction.
_AXES = [
    ("X", "x"),
    ("Y", "y"),
    ("Z", "z"),
]


class JogDialog(TvDialog):
    """
    A movement pad. Each button jogs by the step in the distance field; the
    dialog stays open so several moves can be made. Jogs run on the app via
    run_jog() so they go through the same serialised printer service.
    """

    dialog_title = "Jog"

    def dialog_body(self):
        yield Label("Step (mm):")
        yield Input(value="10", id="dist")
        for label, axis in _AXES:
            with Horizontal(classes="jog-row"):
                yield Static("{} axis:".format(label), classes="jog-label")
                yield Button("{} -".format(label), id="jog-{}-neg".format(axis))
                yield Button("{} +".format(label), id="jog-{}-pos".format(axis))
        with Horizontal(classes="dialog-buttons"):
            yield Button("Home", id="jog-home")
            yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "close":
            self.dismiss(None)
            return
        if bid == "jog-home":
            self.app.run_jog("home")
            return
        # bid is "jog-<axis>-<neg|pos>"
        _, axis, sign = bid.split("-")
        dist = self.query_one("#dist", Input).value.strip()
        if not dist.isdigit() or int(dist) == 0:
            self.app.notify("Enter a whole number of mm", severity="warning")
            return
        direction = "+" if sign == "pos" else "-"
        self.app.run_jog("{}{}{}".format(axis, direction, dist))
