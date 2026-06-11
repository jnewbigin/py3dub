"""Classic Turbo Vision "Open a File" dialog: name field + file list + buttons."""

import fnmatch
import os

from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

from ..widgets import TvDialog


class FilePicker(TvDialog):
    """
    Dismisses with the selected file path, or None if cancelled.

    A Name field (wildcard, default *.gcode) filters the file list. The list
    shows '..', folders as '[name]', then matching files. Selecting a folder
    navigates into it; selecting a file fills the Name field, and activating it
    again (or pressing Open) opens it.
    """

    dialog_title = "Open File"
    PATTERN = "*.gcode"

    def __init__(self, start_dir: str = ".") -> None:
        super().__init__()
        self._dir = os.path.abspath(start_dir)

    def dialog_body(self):
        yield Label("Name")
        yield Input(value=self.PATTERN, id="name")
        with Horizontal(id="fp-row"):
            yield OptionList(id="files")
            with Vertical(classes="fp-buttons"):
                yield Button("Open", id="open")
                yield Button("Cancel", id="cancel")
        yield Static(self._dir, id="cwd")

    def on_mount(self) -> None:
        self._populate()
        # Focus the list so the green selection cursor shows and the arrow keys
        # work immediately (the Name field is still reachable via Tab/click).
        self.query_one("#files", OptionList).focus()

    # -- listing ------------------------------------------------------------
    def _pattern(self) -> str:
        return self.query_one("#name", Input).value.strip() or "*"

    def _populate(self) -> None:
        files = self.query_one("#files", OptionList)
        files.clear_options()
        self.query_one("#cwd", Static).update(self._dir)

        pattern = self._pattern()
        # Wildcard filters files; a bare name shouldn't hide the listing.
        if not any(c in pattern for c in "*?"):
            pattern = "*"

        # Labels are wrapped in Text so directory brackets aren't parsed as
        # Rich markup (e.g. "[debug]" would otherwise render as an empty tag).
        files.add_option(Option(Text(".."), id=os.path.dirname(self._dir)))
        try:
            names = sorted(os.listdir(self._dir), key=str.lower)
        except OSError:
            names = []
        dirs = [n for n in names if os.path.isdir(os.path.join(self._dir, n))]
        plain = [n for n in names if n not in dirs]
        for name in dirs:
            files.add_option(
                Option(Text("[{}]".format(name)), id=os.path.join(self._dir, name))
            )
        for name in plain:
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                files.add_option(Option(Text(name), id=os.path.join(self._dir, name)))
        if files.option_count:
            files.highlighted = 0  # put the green cursor on the first entry

    # -- events -------------------------------------------------------------
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        path = event.option.id or ""
        if os.path.isdir(path):
            self._dir = os.path.abspath(path)
            self._populate()
            return
        name_field = self.query_one("#name", Input)
        if name_field.value == os.path.basename(path):
            self.dismiss(path)  # second activation -> open
        else:
            name_field.value = os.path.basename(path)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._accept()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "open":
            self._accept()
        else:
            self.dismiss(None)

    def _accept(self) -> None:
        name = self.query_one("#name", Input).value.strip()
        if not name:
            return
        # A wildcard just re-filters the listing.
        if any(c in name for c in "*?"):
            self._populate()
            return
        candidate = name if os.path.isabs(name) else os.path.join(self._dir, name)
        if os.path.isdir(candidate):
            self._dir = os.path.abspath(candidate)
            self.query_one("#name", Input).value = self.PATTERN
            self._populate()
            return
        self.dismiss(candidate)
