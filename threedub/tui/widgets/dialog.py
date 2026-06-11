"""Base modal dialog with the Turbo Vision double border + drop shadow."""

from textual.containers import Container, Vertical
from textual.screen import ModalScreen


class TvDialog(ModalScreen):
    """
    A centred modal dialog drawn as a grey box with a double-line border and a
    dark drop shadow (the shadow is a darker panel the box is offset over).

    Subclasses set `dialog_title` and implement `dialog_body()` (a compose-style
    generator of the widgets inside the box).
    """

    BINDINGS = [("escape", "cancel", "Cancel")]

    dialog_title: str = ""

    def compose(self):
        shadow = Container(id="tv-shadow")
        with shadow:
            box = Vertical(id="tv-dialog")
            box.border_title = self.dialog_title
            with box:
                yield from self.dialog_body()

    def dialog_body(self):  # pragma: no cover - overridden
        return iter(())

    def action_cancel(self) -> None:
        self.dismiss(None)
