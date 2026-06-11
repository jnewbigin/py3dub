"""The Turbo Vision style threedub application."""

import logging

from textual.app import App
from textual.binding import Binding

from .loghandler import TextualLogHandler
from .messages import LogLine, OpFailed, OpFinished, StatusUpdated
from .printer_service import PrinterService
from .screens import (AboutDialog, CalibrateDialog, ConnectionDialog,
                      DashboardView, FilamentDialog, FilePicker, JogDialog,
                      PrintDialog)
from .theme import TV_CSS
from .widgets import MenuBar, MenuItem, Pulldown, StatusBar

log = logging.getLogger(__name__)

# Levels -> log-panel text colours (readable on the cyan Message-style panel).
_LEVEL_STYLE = {
    logging.DEBUG: "#005a5a",
    logging.INFO: "#000088",
    logging.WARNING: "#8b4500",
    logging.ERROR: "bold #aa0000",
    logging.CRITICAL: "bold #aa0000",
}


class ThreeDubApp(App):
    CSS = TV_CSS
    TITLE = "threedub"

    BINDINGS = [
        Binding("f1", "about", "Help"),
        Binding("f2", "refresh", "Status"),
        Binding("f5", "print_file", "Print"),
        Binding("f6", "filament", "Filament"),
        Binding("f7", "jog_axes", "Jog"),
        Binding("f9", "menu", "Menu"),
        Binding("f10", "quit", "Quit"),
    ]

    MENU_ITEMS = [
        ("File", "file"),
        ("Printer", "printer"),
        ("Jog", "jog"),
        ("Help", "help"),
    ]
    MENUS = {
        "file": [
            ("Quit", "quit"),
        ],
        "printer": [
            ("Refresh Status", "refresh"),
            ("Connection", "connection"),
            ("Print", "print_file"),
            ("Filament", "filament"),
            ("Calibrate (autolevel)", "calibrate"),
        ],
        "jog": [
            ("Jog axes", "jog_axes"),
            ("Eject", "eject"),
        ],
        "help": [("About", "about")],
    }

    # Actions that need a live connection; disabled/greyed until the printer
    # is online (Refresh/Connection/Quit/About/Menu stay available).
    ONLINE_ACTIONS = {"print_file", "filament", "jog_axes", "eject", "calibrate"}

    def __init__(self, device: str = "/dev/ttyACM0", model: str = "davincimini"):
        super().__init__()
        self.service = PrinterService(device, model)
        self._online = False

    def compose(self):
        yield MenuBar(self.MENU_ITEMS)
        yield DashboardView()
        yield StatusBar(self._statusbar_items())

    def _statusbar_items(self) -> "list[tuple[str, str, bool]]":
        items = []
        for b in self.BINDINGS:
            if not b.description:
                continue
            enabled = b.action not in self.ONLINE_ACTIONS or self._online
            items.append((b.key.upper(), b.description, enabled))
        return items

    def _set_online(self, online: bool) -> None:
        if online == self._online:
            return
        self._online = online
        bars = list(self.query(StatusBar))
        if bars:
            bars[0].set_items(self._statusbar_items())

    def _require_online(self) -> bool:
        if not self._online:
            self.notify("Printer is offline", severity="warning")
            return False
        return True

    def _announce(self, message: str, error: bool = False) -> None:
        """Show `message` as a toast and record it in the log panel."""
        if error:
            log.error(message)
            self.notify(message, severity="error")
        else:
            log.info(message)
            self.notify(message)

    def on_mount(self) -> None:
        # Route the threedub logger into the dashboard log panel. propagate is
        # disabled so records don't also reach the root stderr handler, which
        # would corrupt the full-screen display.
        self._log_handler = TextualLogHandler(self)
        self._tdlog = logging.getLogger("threedub")
        self._tdlog.addHandler(self._log_handler)
        if self._tdlog.level == logging.NOTSET:
            self._tdlog.setLevel(logging.INFO)
        self._log_propagate = self._tdlog.propagate
        self._tdlog.propagate = False

        log.info("threedub GUI started; device %s", self.service.device)
        self.set_interval(10.0, self.refresh_status)
        self.refresh_status()

    def on_unmount(self) -> None:
        handler = getattr(self, "_log_handler", None)
        if handler is not None:
            self._tdlog.removeHandler(handler)
            self._tdlog.propagate = self._log_propagate

    def _dashboard(self) -> "DashboardView | None":
        # Never raise out of a message handler: during screen transitions or
        # teardown the dashboard may briefly not be queryable, and an unhandled
        # NoMatches here is fatal to the whole app.
        views = list(self.query(DashboardView))
        return views[0] if views else None

    def on_log_line(self, msg: LogLine) -> None:
        dash = self._dashboard()
        if dash is not None:
            style = _LEVEL_STYLE.get(msg.levelno, "white")
            dash.write_log(msg.text, style)

    # -- status polling -----------------------------------------------------
    def refresh_status(self) -> None:
        self.run_worker(self._poll_status, thread=True, exclusive=True, group="status")

    def _poll_status(self) -> None:
        try:
            snap = self.service.try_status_snapshot()
        except Exception as e:  # noqa: BLE001 - any failure becomes a UI message
            self.post_message(StatusUpdated(None, error=str(e)))
            return
        if snap is None:
            return  # a long op holds the lock; skip this tick
        self.post_message(StatusUpdated(snap))

    def on_status_updated(self, msg: StatusUpdated) -> None:
        dash = self._dashboard()
        if dash is None:
            return
        if msg.error:
            # Flag offline but keep the last good status on screen rather than
            # blanking everything on a transient poll error.
            log.warning("Status poll failed: %s", msg.error)
            dash.set_offline()
            self._set_online(False)
        elif msg.snapshot is not None:
            dash.update_snapshot(msg.snapshot)
            self._set_online(True)

    # -- menu ---------------------------------------------------------------
    def _menu_hits(self) -> "list[tuple[int, int, str]]":
        """(x, width, menu) for each top menu-bar item, for click hit-testing."""
        return [(m.region.x, m.region.width, m.menu) for m in self.query(MenuItem)]

    def _shortcuts(self) -> "dict[str, str]":
        """action -> shortcut label (e.g. 'print_file' -> 'F5') from the bindings."""
        return {b.action: b.key.upper() for b in self.BINDINGS}

    def _highlight_menu(self, menu: "str | None") -> None:
        """Turn the open menu's bar item green (Turbo Vision style)."""
        for m in self.query(MenuItem):
            m.set_class(m.menu == menu, "-active")

    def _open_menu(self, menu: str, x_offset: int) -> None:
        self._highlight_menu(menu)
        disabled = set() if self._online else set(self.ONLINE_ACTIONS)
        self.push_screen(
            Pulldown(
                self.MENUS.get(menu, []),
                x_offset,
                self._menu_hits(),
                self._shortcuts(),
                disabled,
            ),
            self._dispatch_menu,
        )

    def on_menu_item_selected(self, message: MenuItem.Selected) -> None:
        self._open_menu(message.item.menu, message.item.region.x)

    def _dispatch_menu(self, result) -> None:
        # Result is ("action", name), ("switch", menu), or None. Call the action
        # method directly rather than run_action(), which is a coroutine that
        # would need awaiting -- this runs from a sync push_screen callback.
        if not result:
            self._highlight_menu(None)
            return
        kind, value = result
        if kind == "switch":
            for m in self.query(MenuItem):
                if m.menu == value:
                    self._open_menu(value, m.region.x)
                    return
            self._highlight_menu(None)
        elif kind == "action":
            self._highlight_menu(None)
            method = getattr(self, "action_{}".format(value), None)
            if method is not None:
                method()

    # -- actions ------------------------------------------------------------
    def action_menu(self) -> None:
        items = list(self.query(MenuItem))
        if items:
            self._open_menu(items[0].menu, items[0].region.x)

    def action_refresh(self) -> None:
        self.refresh_status()

    def action_print_file(self) -> None:
        # Pick the file first, then confirm/upload it.
        if not self._require_online():
            return
        self.push_screen(FilePicker("."), self._print_selected)

    def _print_selected(self, path: "str | None") -> None:
        if path:
            self.push_screen(PrintDialog(path))

    def action_filament(self) -> None:
        if not self._require_online():
            return
        self.push_screen(FilamentDialog(), self._run_filament)

    def action_calibrate(self) -> None:
        if not self._require_online():
            return
        self.push_screen(CalibrateDialog())

    def action_jog_axes(self) -> None:
        if not self._require_online():
            return
        self.push_screen(JogDialog())

    def action_eject(self) -> None:
        if not self._require_online():
            return
        self._op("eject", self.service.eject)

    def action_connection(self) -> None:
        self.push_screen(ConnectionDialog(self.service.device), self._set_device)

    def action_about(self) -> None:
        self.push_screen(AboutDialog())

    def action_quit(self) -> None:
        self.exit()

    # -- callbacks / workers ------------------------------------------------
    def _set_device(self, device: "str | None") -> None:
        if device:
            self.service.set_device(device)
            self._announce("Device set to {}".format(device))
            self.refresh_status()

    def _run_filament(self, action: "str | None") -> None:
        ops = {
            "load": self.service.load,
            "unload": self.service.unload,
            "unlock": self.service.unlock,
        }
        if action in ops:
            self._op(action, ops[action])

    def run_jog(self, command: str) -> None:
        # Jogging is frequent, so log to the panel rather than raising a toast
        # per move. Each jog is its own worker, serialised by the service lock.
        log.info("Jog %s", command)
        self.run_worker(lambda: self._jog_worker(command), thread=True, group="jog")

    def _jog_worker(self, command: str) -> None:
        try:
            self.service.jog(command)
        except Exception as e:  # noqa: BLE001 - report to the UI
            log.error("Jog %s failed: %s", command, e)

    def _op(self, name: str, fn) -> None:
        self._announce("{}...".format(name.capitalize()))
        self.run_worker(lambda: self._op_worker(name, fn), thread=True, group="op")

    def _op_worker(self, name: str, fn) -> None:
        try:
            fn()
            self.post_message(OpFinished(name))
        except Exception as e:  # noqa: BLE001 - report to the UI
            self.post_message(OpFailed(name, str(e)))

    # Completion verb per operation. load/unload only kick off a longer action
    # on the printer (heat + feed/retract), so they are "initiated", not done.
    _OP_DONE = {"load": "initiated", "unload": "initiated"}

    def on_op_finished(self, msg: OpFinished) -> None:
        verb = self._OP_DONE.get(msg.name, "complete")
        detail = " ({})".format(msg.detail) if msg.detail else ""
        self._announce("{} {}{}".format(msg.name.capitalize(), verb, detail))

    def on_op_failed(self, msg: OpFailed) -> None:
        self._announce(
            "{} failed: {}".format(msg.name.capitalize(), msg.error), error=True
        )
