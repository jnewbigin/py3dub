"""Tests for the Turbo Vision TUI: snapshot extraction and a Pilot smoke test."""

import asyncio
from unittest import TestCase

from threedub.printers import XYZStatus
from threedub.tui.app import ThreeDubApp
from threedub.tui.messages import UploadProgress
from threedub.tui.printer_service import StatusSnapshot, snapshot_from_status

# A representative status response (subset of the real 'XYZv3/query=a' reply).
SAMPLE_STATUS = "\n".join(
    [
        "p:da Vinci Mini W",
        "n:MINIW",
        "4:192.168.2.50",
        "b:28.5",
        "t:31.0",
        "d:42,750,1800",
        "f:1180,0",
        "j:9505,0",
        "$",
    ]
)


class SnapshotTests(TestCase):
    def _snap(self) -> StatusSnapshot:
        status = XYZStatus()
        status.parse(SAMPLE_STATUS)
        return snapshot_from_status(status)

    def test_scalar_fields(self):
        snap = self._snap()
        self.assertEqual(snap.model, "da Vinci Mini W")
        self.assertEqual(snap.name, "MINIW")
        self.assertEqual(snap.ip, "192.168.2.50")
        self.assertEqual(snap.bed_temp, "28.5")
        self.assertEqual(snap.extruder_temp, "31.0")

    def test_job_progress(self):
        snap = self._snap()
        self.assertEqual(snap.progress_pct, 42)
        self.assertEqual(snap.elapsed, "750")
        self.assertEqual(snap.estimated, "1800")

    def test_filament_list(self):
        snap = self._snap()
        self.assertEqual(snap.filament, ["1180", "0"])

    def test_empty_status_is_safe(self):
        snap = snapshot_from_status(XYZStatus())
        self.assertEqual(snap.model, "")
        self.assertIsNone(snap.progress_pct)

    def test_state_code_parsed(self):
        snap = self._snap()
        self.assertEqual(snap.state_code, 9505)

    def test_ip_extracted_from_wlan_json(self):
        status = XYZStatus()
        status.parse('4:{"wlan":{"ip":"192.168.2.45","ssid":"x"}}\n$')
        self.assertEqual(snapshot_from_status(status).ip, "192.168.2.45")

    def test_state_decode_label(self):
        from threedub.tui.printer_service import StatusSnapshot
        from threedub.tui.screens.dashboard import _state_text

        self.assertEqual(
            _state_text(StatusSnapshot(state="9511, 0", state_code=9511)),
            "9511, 0 (idle)",
        )
        # Codes filled in from miniMover's enum
        self.assertEqual(
            _state_text(StatusSnapshot(state="9534, 5", state_code=9534)),
            "9534, 5 (homing)",
        )
        self.assertEqual(
            _state_text(StatusSnapshot(state="9501", state_code=9501)),
            "9501 (heating)",
        )
        # Unknown code -> shown raw, no label
        self.assertEqual(
            _state_text(StatusSnapshot(state="1234, 0", state_code=1234)),
            "1234, 0",
        )


class TuiPilotTests(TestCase):
    def _app(self) -> ThreeDubApp:
        app = ThreeDubApp()
        # Never touch a real device during tests.
        app.service.try_status_snapshot = lambda: StatusSnapshot(  # type: ignore[assignment]
            model="Mini W", bed_temp="25", progress_pct=10
        )
        return app

    def test_dashboard_renders_status(self):
        async def run():
            app = self._app()
            async with app.run_test(size=(96, 28)) as pilot:
                await pilot.pause()
                await pilot.pause()
                panel = str(app.query_one("#panel-printer").renderable)
                self.assertIn("Mini W", panel)

        asyncio.run(run())

    def test_menu_and_dialogs_open(self):
        async def run():
            app = self._app()
            async with app.run_test(size=(96, 28)) as pilot:
                await pilot.pause()
                # F9 opens the File pulldown
                await pilot.press("f9")
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "Pulldown")
                await pilot.press("escape")
                await pilot.pause()
                # Each action opens its dialog
                for action, name in [
                    ("print_file", "FilePicker"),
                    ("connection", "ConnectionDialog"),
                    ("filament", "FilamentDialog"),
                    ("about", "AboutDialog"),
                ]:
                    await app.run_action(action)
                    await pilot.pause()
                    await pilot.pause()
                    self.assertEqual(type(app.screen).__name__, name)
                    await pilot.press("escape")
                    await pilot.pause()

        asyncio.run(run())

    def test_file_menu_quit_exits(self):
        # The File menu has only Quit, and selecting it must quit the app.
        async def run():
            app = self._app()
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                self.assertEqual(app.MENUS["file"], [("Quit", "quit")])
                await pilot.press("f9")
                await pilot.pause()
                await pilot.click("#mi-quit")
                for _ in range(6):
                    await pilot.pause()
                self.assertFalse(app.is_running)

        asyncio.run(run())

    def test_clicking_another_menu_item_switches_menu(self):
        import types

        from threedub.tui.widgets import MenuItem, Pulldown

        async def run():
            app = self._app()
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                hits = {m.menu: m.region.x for m in app.query(MenuItem)}
                printer = [m for m in app.query(MenuItem) if m.menu == "printer"][0]
                app._open_menu("printer", printer.region.x)
                await pilot.pause()
                await pilot.pause()
                self.assertEqual([a for _, a in app.screen._entries][0], "refresh")
                # Click the File item on the menu-bar row -> switch to File menu
                app.screen.on_click(
                    types.SimpleNamespace(screen_x=hits["file"], screen_y=0)
                )
                await pilot.pause()
                await pilot.pause()
                self.assertIsInstance(app.screen, Pulldown)
                self.assertEqual([a for _, a in app.screen._entries], ["quit"])

        asyncio.run(run())

    def test_clicking_outside_closes_menu(self):
        import types

        async def run():
            app = self._app()
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                await pilot.press("f9")
                await pilot.pause()
                # Click in the middle of the desktop, away from the menu
                app.screen.on_click(types.SimpleNamespace(screen_x=60, screen_y=18))
                await pilot.pause()
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "Screen")

        asyncio.run(run())

    def test_menu_dispatch_runs_action(self):
        # A menu selection must actually invoke the action (regression: the
        # dispatch used to call an un-awaited coroutine and do nothing).
        async def run():
            from threedub.tui.widgets import Pulldown

            app = self._app()
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                app.push_screen(Pulldown(app.MENUS["printer"], 0), app._dispatch_menu)
                await pilot.pause()
                await pilot.click("#mi-connection")
                for _ in range(4):
                    await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "ConnectionDialog")

        asyncio.run(run())

    def test_jog_dialog_sends_axis_commands(self):
        from textual.widgets import Input

        async def run():
            app = self._app()
            sent = []
            app.service.jog = lambda cmd: sent.append(cmd)  # type: ignore[assignment]
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                await app.run_action("jog_axes")
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "JogDialog")
                app.screen.query_one("#dist", Input).value = "25"
                await pilot.click("#jog-x-pos")
                await pilot.click("#jog-z-neg")
                await pilot.click("#jog-home")
                for _ in range(8):
                    await pilot.pause()
                self.assertEqual(sent, ["x+25", "z-25", "home"])

        asyncio.run(run())

    def test_eject_action_runs_sequence(self):
        async def run():
            app = self._app()
            ejected = []
            app.service.eject = lambda: ejected.append(True)  # type: ignore[assignment]
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                self.assertEqual(app.MENUS["jog"][1], ("Eject", "eject"))
                await app.run_action("eject")
                for _ in range(6):
                    await pilot.pause()
                self.assertEqual(ejected, [True])

        asyncio.run(run())

    def test_online_offline_indicator(self):
        async def run():
            app = ThreeDubApp()
            ok = {"fail": False}

            def poll():
                if ok["fail"]:
                    raise OSError("unreachable")
                return StatusSnapshot(model="Mini W", state="9511, 0", state_code=9511)

            app.service.try_status_snapshot = poll  # type: ignore[assignment]
            async with app.run_test(size=(60, 12)) as pilot:
                await pilot.pause()
                await pilot.pause()
                panel = str(app.query_one("#panel-printer").renderable)
                self.assertIn("Online", panel)
                self.assertNotIn("Offline", panel)
                # A failed poll flips it to Offline but keeps the last status
                ok["fail"] = True
                app.refresh_status()
                for _ in range(5):
                    await pilot.pause()
                panel = str(app.query_one("#panel-printer").renderable)
                self.assertIn("Offline", panel)
                self.assertIn("Mini W", panel)  # last-known status retained

        asyncio.run(run())

    def test_partial_status_does_not_blank_display(self):
        # The printer often replies with only some fields; a partial/empty
        # snapshot must merge onto the last good one, not reset it to "-".
        async def run():
            app = ThreeDubApp()
            seq = [
                StatusSnapshot(model="Mini W", bed_temp="28", extruder_temp="31"),
                StatusSnapshot(),  # empty reply
                StatusSnapshot(bed_temp="29"),  # partial reply
            ]
            state = {"i": 0}

            def fake():
                i = min(state["i"], len(seq) - 1)
                state["i"] += 1
                return seq[i]

            app.service.try_status_snapshot = fake  # type: ignore[assignment]
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                for _ in range(3):
                    app.refresh_status()
                    await pilot.pause()
                    await pilot.pause()
                printer = str(app.query_one("#panel-printer").renderable)
                temps = str(app.query_one("#panel-temps").renderable)
                self.assertIn("Mini W", printer)  # kept across empty poll
                self.assertIn("29", temps)  # bed updated by partial poll
                self.assertIn("31", temps)  # extruder retained

        asyncio.run(run())

    def test_log_panel_receives_logger_records(self):
        async def run():
            import logging

            from textual.widgets import RichLog

            app = self._app()
            async with app.run_test(size=(96, 32)) as pilot:
                await pilot.pause()
                logging.getLogger("threedub.printers").info("unit-test-marker")
                await pilot.pause()
                lines = app.query_one("#log", RichLog).lines
                text = "\n".join("".join(seg.text for seg in s) for s in lines)
                self.assertIn("unit-test-marker", text)

        asyncio.run(run())

    def test_print_dialog_progress_bar_advances(self):
        from threedub.tui.screens import PrintDialog

        async def run():
            app = self._app()
            async with app.run_test(size=(96, 28)) as pilot:
                await pilot.pause()
                app.push_screen(PrintDialog("part.3w"))
                await pilot.pause()
                from textual.widgets import ProgressBar

                dialog = app.screen
                dialog.post_message(UploadProgress(1, 2))
                await pilot.pause()
                bar = dialog.query_one("#up-bar", ProgressBar)
                self.assertEqual(bar.progress, 50)

        asyncio.run(run())


class FilePickerTests(TestCase):
    """The classic-style Open File dialog (Name field + file list + buttons)."""

    def _make_dir(self):
        import os
        import tempfile

        d = tempfile.mkdtemp()
        for f in ("a.gcode", "b.3w", "c.txt"):
            open(os.path.join(d, f), "w").close()
        os.mkdir(os.path.join(d, "sub"))
        return d

    def _labels(self, picker):
        from textual.widgets import OptionList

        return [str(o.prompt) for o in picker.query_one("#files", OptionList)._options]

    def _open(self, app, d, result):
        from threedub.tui.screens.filepicker import FilePicker

        app.push_screen(FilePicker(d), lambda r: result.update(r=r))

    def test_lists_parent_dirs_and_filtered_files(self):
        from threedub.tui.printer_service import StatusSnapshot

        async def run():
            d = self._make_dir()
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            async with app.run_test(size=(80, 26)) as pilot:
                await pilot.pause()
                self._open(app, d, {})
                for _ in range(5):
                    await pilot.pause()
                labels = self._labels(app.screen)
                # parent, the folder, and only the .gcode file (default filter)
                self.assertEqual(labels, ["..", "[sub]", "a.gcode"])

        asyncio.run(run())

    def test_wildcard_shows_all_files(self):
        from textual.widgets import Input

        from threedub.tui.printer_service import StatusSnapshot

        async def run():
            d = self._make_dir()
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            async with app.run_test(size=(80, 26)) as pilot:
                await pilot.pause()
                self._open(app, d, {})
                for _ in range(5):
                    await pilot.pause()
                picker = app.screen
                picker.query_one("#name", Input).value = "*"
                picker._accept()
                await pilot.pause()
                self.assertEqual(
                    self._labels(picker), ["..", "[sub]", "a.gcode", "b.3w", "c.txt"]
                )

        asyncio.run(run())

    def test_selecting_directory_navigates(self):
        import os
        import types

        from textual.widgets import Static

        from threedub.tui.printer_service import StatusSnapshot

        async def run():
            d = self._make_dir()
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            async with app.run_test(size=(80, 26)) as pilot:
                await pilot.pause()
                self._open(app, d, {})
                for _ in range(5):
                    await pilot.pause()
                picker = app.screen
                sub = os.path.join(d, "sub")
                event = types.SimpleNamespace(option=types.SimpleNamespace(id=sub))
                picker.on_option_list_option_selected(event)
                await pilot.pause()
                self.assertEqual(str(picker.query_one("#cwd", Static).renderable), sub)

        asyncio.run(run())

    def test_double_select_opens_file(self):
        import os
        import types

        from threedub.tui.printer_service import StatusSnapshot

        async def run():
            d = self._make_dir()
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            result = {}
            async with app.run_test(size=(80, 26)) as pilot:
                await pilot.pause()
                self._open(app, d, result)
                for _ in range(5):
                    await pilot.pause()
                picker = app.screen
                path = os.path.join(d, "a.gcode")
                event = types.SimpleNamespace(option=types.SimpleNamespace(id=path))
                picker.on_option_list_option_selected(event)  # fills name
                self.assertIsInstance(app.screen, picker.__class__)
                picker.on_option_list_option_selected(event)  # opens
                for _ in range(5):
                    await pilot.pause()
                self.assertEqual(result.get("r"), path)

        asyncio.run(run())


class CalibrateDialogTests(TestCase):
    """Drives the calibrate dialog with a fake service that uses the real io.

    Buttons are pressed by invoking the handler directly rather than via
    pilot.click(): clicks on a modal-over-modal don't reliably route in the test
    harness, and a missed click would strand the worker blocked on confirm().
    """

    @staticmethod
    def _fake_calibrate(io, step_timeout=None):
        io.write("Waiting for status (9535, 41)\n")
        io.confirm("lower the sensor, then press Enter")  # blocks until ack
        io.write("detectorok\n")
        io.confirm("raise the sensor, then press Enter")  # blocks until ack
        io.write("mesh data ready\n")

    @staticmethod
    def _press(dialog, button_id):
        import types

        dialog.on_button_pressed(
            types.SimpleNamespace(button=types.SimpleNamespace(id=button_id))
        )

    async def _wait_state(self, app, state, tries=100):
        for _ in range(tries):
            if getattr(app.screen, "_state", None) == state:
                return
            await asyncio.sleep(0.02)
        self.fail(
            "never reached state {!r} (got {!r})".format(state, app.screen._state)
        )

    def test_full_round_trip(self):
        async def run():
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            app.service.calibrate = self._fake_calibrate  # type: ignore[assignment]
            async with app.run_test(size=(86, 28)) as pilot:
                await pilot.pause()
                await app.run_action("calibrate")
                await pilot.pause()
                dlg = app.screen
                self.assertEqual(type(dlg).__name__, "CalibrateDialog")
                self.assertEqual(dlg._state, "ready")

                # Start -> first physical-step prompt
                self._press(dlg, "cal-start")
                await self._wait_state(app, "awaiting_confirm")
                self.assertIn(
                    "lower", str(dlg.query_one("#cal-instruction").renderable)
                )

                # Close is refused while awaiting confirmation
                self._press(dlg, "cal-close")
                await pilot.pause()
                self.assertIs(app.screen, dlg)

                # Continue -> second prompt
                self._press(dlg, "cal-continue")
                await self._wait_state(app, "awaiting_confirm")
                self.assertIn(
                    "raise", str(dlg.query_one("#cal-instruction").renderable)
                )

                # Continue -> finished, then Close dismisses
                self._press(dlg, "cal-continue")
                await self._wait_state(app, "done")
                self._press(dlg, "cal-close")
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "Screen")

        asyncio.run(run())

    def test_error_path(self):
        from threedub.printers import PrinterError

        def boom(io, step_timeout=None):
            raise PrinterError("stuck; power-cycle the printer")

        async def run():
            app = ThreeDubApp()
            app.service.try_status_snapshot = lambda: StatusSnapshot(model="x")
            app.service.calibrate = boom  # type: ignore[assignment]
            async with app.run_test(size=(86, 28)) as pilot:
                await pilot.pause()
                await app.run_action("calibrate")
                await pilot.pause()
                self._press(app.screen, "cal-start")
                await self._wait_state(app, "error")
                self.assertIn(
                    "power-cycle",
                    str(app.screen.query_one("#cal-instruction").renderable),
                )

        asyncio.run(run())


class OnlineGatingTests(TestCase):
    """Functions needing the printer are disabled/greyed until it's online."""

    def _app(self):
        app = ThreeDubApp()
        self._online = {"ok": False}

        def poll():
            if self._online["ok"]:
                return StatusSnapshot(model="x")
            raise OSError("offline")

        app.service.try_status_snapshot = poll  # type: ignore[assignment]
        return app

    async def _go_online(self, app, pilot):
        self._online["ok"] = True
        app.refresh_status()
        for _ in range(15):
            await pilot.pause()
            if app._online:
                return
        self.fail("never went online")

    def test_action_blocked_offline_allowed_online(self):
        async def run():
            app = self._app()
            async with app.run_test(size=(86, 28)) as pilot:
                await pilot.pause()
                await pilot.pause()
                self.assertFalse(app._online)
                await app.run_action("print_file")
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "Screen")  # blocked
                await self._go_online(app, pilot)
                await app.run_action("print_file")
                await pilot.pause()
                self.assertEqual(type(app.screen).__name__, "FilePicker")

        asyncio.run(run())

    def test_menu_items_greyed_offline(self):
        async def run():
            from threedub.tui.widgets import MenuItem

            app = self._app()
            async with app.run_test(size=(86, 28)) as pilot:
                await pilot.pause()
                await pilot.pause()
                printer = [m for m in app.query(MenuItem) if m.menu == "printer"][0]
                app._open_menu("printer", printer.region.x)
                await pilot.pause()
                disabled = {
                    it.action_name
                    for it in app.screen.query("PulldownItem")
                    if it.has_class("pd-disabled")
                }
                self.assertEqual(disabled, {"print_file", "filament", "calibrate"})

        asyncio.run(run())

    def test_statusbar_greys_offline_keys(self):
        async def run():
            from threedub.tui.widgets import StatusBar

            app = self._app()
            async with app.run_test(size=(86, 28)) as pilot:
                await pilot.pause()
                await pilot.pause()

                def styled(bar):
                    t = bar.renderable
                    return {
                        t.plain[s.start : s.end].strip(): str(s.style) for s in t.spans
                    }

                off = styled(app.query_one(StatusBar))
                self.assertEqual(off["F5 Print"], "#666666")
                await self._go_online(app, pilot)
                on = styled(app.query_one(StatusBar))
                self.assertEqual(on["F5"], "bold #aa0000")

        asyncio.run(run())
