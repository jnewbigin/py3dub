"""Turbo Vision style bottom status bar (grey strip, red function keys)."""

from rich.text import Text
from textual.widgets import Static


class StatusBar(Static):
    """Renders a row of "Fn Label" hints, keys in red, on a grey strip.

    Items are (key, label, enabled); disabled hints are greyed out.
    """

    def __init__(self, items: "list[tuple[str, str, bool]]") -> None:
        super().__init__(self._build(items))

    def set_items(self, items: "list[tuple[str, str, bool]]") -> None:
        self.update(self._build(items))

    @staticmethod
    def _build(items: "list[tuple[str, str, bool]]") -> Text:
        text = Text()
        for key, label, enabled in items:
            text.append("  ")
            if enabled:
                text.append(key, style="bold #aa0000")
                text.append(" ")
                text.append(label)
            else:
                text.append("{} {}".format(key, label), style="#666666")
        return text
