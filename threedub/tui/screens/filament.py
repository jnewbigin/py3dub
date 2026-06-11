"""Filament actions: load, unload, unlock. Dismisses with the chosen action."""

from textual.containers import Horizontal
from textual.widgets import Button, Static

from ..widgets import TvDialog


class FilamentDialog(TvDialog):
    """Dismisses with 'load', 'unload', 'unlock', or None."""

    dialog_title = "Filament"

    def dialog_body(self):
        yield Static("Choose a filament action:")
        with Horizontal(classes="dialog-buttons"):
            yield Button("Load", id="load")
            yield Button("Unload", id="unload")
            yield Button("Unlock", id="unlock")
            yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        action = event.button.id
        self.dismiss(None if action == "cancel" else action)
