"""Turbo Vision style top menu bar with drop-down menus."""

from rich.text import Text
from textual.containers import Container, Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Static


def _hotkey_label(
    label: str, shortcut: str = "", width: int = 0, disabled: bool = False
) -> Text:
    """Render a menu label with a red hot-key first letter and an optional
    right-aligned shortcut, padded to `width` columns (Turbo Vision style).
    Disabled items get no hot-key highlight and are greyed via CSS."""
    text = Text()
    if disabled:
        text.append(label)  # no hot-key highlight; CSS greys it
    elif label:
        text.append(label[0], style="bold #aa0000")
        text.append(label[1:])
    if shortcut:
        pad = max(1, width - len(label) - len(shortcut))
        text.append(" " * pad)
        text.append(shortcut)
    return text


class MenuItem(Static):
    """A single clickable label in the menu bar (first letter highlighted)."""

    class Selected(Message):
        def __init__(self, item: "MenuItem") -> None:
            super().__init__()
            self.item = item

    def __init__(self, label: str, menu: str) -> None:
        # Highlight the first character as the Turbo Vision hot key.
        super().__init__(_hotkey_label(label))
        self.menu = menu
        self.label_text = label

    def on_click(self) -> None:
        self.post_message(self.Selected(self))


class PulldownItem(Static):
    """A single clickable row inside a Pulldown (renders the full hot-key label)."""

    def __init__(
        self,
        label: str,
        action: str,
        shortcut: str = "",
        width: int = 0,
        disabled: bool = False,
    ):
        super().__init__(
            _hotkey_label(label, shortcut, width, disabled),
            id="mi-{}".format(action),
        )
        self.action_name = action
        self._disabled = disabled
        if disabled:
            self.add_class("pd-disabled")

    def on_click(self) -> None:
        if not self._disabled:
            self.screen.select_action(self.action_name)


class MenuBar(Horizontal):
    """The bar across the top; each item opens a Pulldown."""

    def __init__(self, items: "list[tuple[str, str]]") -> None:
        super().__init__()
        self._items = items

    def compose(self):
        for label, menu in self._items:
            yield MenuItem(label, menu)


class Pulldown(ModalScreen):
    """
    A drop-down list of actions, positioned under its menu item. Each entry is a
    (label, action) pair. The screen is dismissed with one of:

      ("action", name)  -- an entry was chosen; the app runs that action
      ("switch", menu)  -- another menu-bar item was clicked; open that menu
      None              -- the menu was cancelled / clicked away

    While open this modal captures all clicks, so it also hit-tests the menu-bar
    row itself: clicking a different top item switches menus, and clicking
    anywhere outside the menu closes it.
    """

    BINDINGS = [("escape", "dismiss_menu", "Close")]

    def __init__(
        self,
        entries: "list[tuple[str, str]]",
        x_offset: int = 0,
        menu_hits: "list[tuple[int, int, str]] | None" = None,
        shortcuts: "dict[str, str] | None" = None,
        disabled: "set[str] | None" = None,
    ) -> None:
        super().__init__()
        self._entries = entries
        self._x_offset = x_offset
        # (x, width, menu) for each top menu-bar item, so we can switch menus.
        self._menu_hits = menu_hits or []
        # action -> shortcut label (e.g. "print_file" -> "F5"), shown right-aligned.
        self._shortcuts = shortcuts or {}
        # action names that are unavailable (greyed, non-selectable).
        self._disabled = disabled or set()

    def compose(self):
        # Width to pad items to, so the shortcuts line up on the right edge.
        width = max(
            len(label) + len(self._shortcuts.get(action, "")) + 2
            for label, action in self._entries
        )
        shadow = Container(id="pulldown-shadow")
        shadow.styles.offset = (self._x_offset, 1)
        with shadow:
            box = Vertical(id="pulldown-box")
            # Explicit width (content + padding 2 + border 2) so the shortcut
            # column isn't clipped by Textual's circular auto-width resolution.
            box.styles.width = width + 4
            with box:
                for label, action in self._entries:
                    yield PulldownItem(
                        label,
                        action,
                        self._shortcuts.get(action, ""),
                        width,
                        disabled=action in self._disabled,
                    )

    def select_action(self, action: str) -> None:
        self.dismiss(("action", action))

    def on_click(self, event) -> None:
        box = self.query_one("#pulldown-box", Vertical)
        if box.region.contains(event.screen_x, event.screen_y):
            return  # inside the open menu; let the buttons handle it
        # Clicking another item on the menu bar (row 0) switches to it.
        if event.screen_y == 0:
            for x, width, menu in self._menu_hits:
                if x <= event.screen_x < x + width:
                    self.dismiss(("switch", menu))
                    return
        self.dismiss(None)  # clicked away -> close

    def action_dismiss_menu(self) -> None:
        self.dismiss(None)
