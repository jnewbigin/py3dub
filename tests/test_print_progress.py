"""Unit tests for the print_data progress callback and the PrinterIO seam."""

import os
import threading
import time
from unittest import TestCase

from threedub.printers import DaVinciMini, PrinterIO


class _FakeConn:
    """A no-op connection that satisfies the context-manager protocol."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def writeline(self, *a, **k):
        pass

    def write(self, *a, **k):
        pass

    def wait_for_ok(self, *a, **k):
        pass


class PrintProgressTests(TestCase):
    def _printer(self):
        p = DaVinciMini("/dev/null")
        p.connect = lambda *a, **k: _FakeConn()  # type: ignore[assignment]
        return p

    def test_progress_called_per_chunk_plus_final(self):
        p = self._printer()
        data = b"x" * (8192 * 3 + 10)  # 4 chunks
        chunks = (len(data) + 8191) // 8192
        calls = []
        p.print_data("part.3w", data=data, progress=lambda d, t: calls.append((d, t)))

        # one callback per uploaded chunk, plus a final completion call
        self.assertEqual(len(calls), chunks + 1)
        self.assertEqual([d for d, _ in calls], [1, 2, 3, 4, 4])
        self.assertTrue(all(t == chunks for _, t in calls))
        self.assertEqual(calls[-1], (chunks, chunks))

    def test_progress_is_monotonic(self):
        p = self._printer()
        data = b"y" * (8192 * 5)
        seen = []
        p.print_data("part.3w", data=data, progress=lambda d, t: seen.append(d))
        self.assertEqual(seen, sorted(seen))

    def test_print_without_progress_is_unchanged(self):
        # The CLI passes no progress callback; this must still work.
        p = self._printer()
        p.print_data("part.3w", data=b"z" * 100)  # no exception => pass

    def test_final_block_declares_actual_length(self):
        # The short final block must declare its real length, not the full
        # block size, or the printer receives a corrupt file and won't print.
        import struct

        written = []

        class _RecConn(_FakeConn):
            def write(self, data):
                written.append(data)

        p = DaVinciMini("/dev/null")
        p.connect = lambda *a, **k: _RecConn()  # type: ignore[assignment]
        data = b"x" * (8192 * 2 + 100)  # 3 blocks: 8192, 8192, 100
        p.print_data("part.3w", data=data)

        blocks = [w for w in written if isinstance(w, (bytes, bytearray))]
        self.assertEqual(len(blocks), 3)
        # header is <int32 block#><int32 length>
        self.assertEqual(struct.unpack(">l", blocks[-1][4:8])[0], 100)
        self.assertEqual(struct.unpack(">l", blocks[0][4:8])[0], 8192)


class EjectSequenceTests(TestCase):
    def _fast(self, p):
        p.io.write = lambda *a, **k: None  # silence the wait dots
        p.EJECT_START_TIMEOUT = 0.05
        p.EJECT_POLL_INTERVAL = 0.0

    def test_eject_sends_moves_in_order(self):
        p = DaVinciMini("/dev/null")
        self._fast(p)
        p.printer_state = lambda: (9511, 0)  # always idle
        moves = []
        p.jog = lambda cmd: moves.append(cmd)
        p.eject()
        self.assertEqual(moves, ["y+200", "x-150", "x+75", "z+150"])

    def test_eject_waits_for_each_move_to_finish(self):
        # After each jog the printer reports "moving" for a couple of polls
        # before returning to idle; the next jog must not be sent until then.
        p = DaVinciMini("/dev/null")
        self._fast(p)
        moving = {"polls": 0}
        events = []

        def fake_state():
            if moving["polls"] > 0:
                moving["polls"] -= 1
                return (9532, 0)  # jog mode -> not idle
            return (9511, 0)  # idle

        def fake_jog(cmd):
            # A new jog must never be issued while the previous move is running.
            self.assertEqual(moving["polls"], 0, "jog sent before previous finished")
            events.append(cmd)
            moving["polls"] = 2  # next two polls report motion

        p.printer_state = fake_state
        p.jog = fake_jog
        p.eject()
        self.assertEqual(events, ["y+200", "x-150", "x+75", "z+150"])


class WaitForStatusTimeoutTests(TestCase):
    def test_timeout_raises(self):
        from threedub.printers import PrinterError

        p = DaVinciMini("/dev/null")
        p.io.write = lambda *a, **k: None
        p.printer_state = lambda: (1234, 0)  # never matches
        with self.assertRaises(PrinterError):
            p.wait_for_status((9511, None), interval=0.01, timeout=0.05)


class PrinterIOTests(TestCase):
    def test_default_is_printerio(self):
        self.assertIsInstance(DaVinciMini("/dev/null").io, PrinterIO)

    def test_tui_io_confirm_blocks_until_acknowledge(self):
        from threedub.tui.printer_service import TuiPrinterIO

        writes = []
        io = TuiPrinterIO(on_write=writes.append)
        done = []
        t = threading.Thread(target=lambda: (io.confirm("press"), done.append(True)))
        t.start()
        time.sleep(0.05)
        self.assertEqual(done, [])  # still blocked
        io.acknowledge()
        t.join(timeout=1)
        self.assertEqual(done, [True])
        self.assertIn("press\n", "".join(writes))

    def test_tui_io_read_command_queue(self):
        from threedub.tui.printer_service import TuiPrinterIO

        io = TuiPrinterIO()
        io.submit_command("hello")
        self.assertEqual(io.read_command(), "hello")

    def test_tui_io_on_prompt_fires_before_blocking(self):
        from threedub.tui.printer_service import TuiPrinterIO

        prompts = []
        io = TuiPrinterIO(on_prompt=prompts.append)
        done = []
        t = threading.Thread(target=lambda: (io.confirm("lower"), done.append(True)))
        t.start()
        time.sleep(0.05)
        self.assertEqual(prompts, ["lower"])  # fired before blocking
        self.assertEqual(done, [])  # still waiting on acknowledge
        io.acknowledge()
        t.join(timeout=1)
        self.assertEqual(done, [True])


class CalibrateTests(TestCase):
    def test_command_sequence(self):
        # Walk a fresh calibration: idle -> lower (41) -> raise (44) -> idle,
        # auto-acknowledging the manual steps, and assert the command order.
        p = DaVinciMini("/dev/null")
        p.io.write = lambda *a, **k: None
        p.io.confirm = lambda *a, **k: None
        phase = {"v": "idle"}
        states = {"idle": (9511, 0), "lower": (9535, 41), "raise": (9535, 44)}
        p.printer_state = lambda: states[phase["v"]]
        cmds = []

        def action(cmd):
            cmds.append(cmd)
            if cmd == "calibratejr:new":
                phase["v"] = "lower"
            elif cmd == "calibratejr:detectorok":
                phase["v"] = "raise"
            elif cmd == "calibratejr:release":
                phase["v"] = "idle"

        p.action_cmd = action
        p.connect = lambda *a, **k: _FakeConn()
        p.read_response = lambda conn, expect=None: "mesh"
        p.calibrate(step_timeout=2)
        self.assertEqual(
            cmds,
            ["calibratejr:new", "calibratejr:detectorok", "calibratejr:release"],
        )

    def test_stuck_state_raises(self):
        from threedub.printers import PrinterError

        p = DaVinciMini("/dev/null")
        p.io.write = lambda *a, **k: None
        p.printer_state = lambda: (9535, 48)  # locked mid-calibration
        with self.assertRaises(PrinterError):
            p.calibrate(step_timeout=2)


class ServiceCalibrateTests(TestCase):
    def _service(self):
        from threedub.tui.printer_service import PrinterService

        return PrinterService("/dev/null", "davincimini")

    def test_swaps_io_during_and_restores_after(self):
        from threedub.tui.printer_service import TuiPrinterIO

        svc = self._service()
        original = svc.printer.io
        seen = []
        svc.printer.calibrate = lambda step_timeout=None: seen.append(
            type(svc.printer.io).__name__
        )
        svc.calibrate(TuiPrinterIO())
        self.assertEqual(seen, ["TuiPrinterIO"])  # injected for the run
        self.assertIs(svc.printer.io, original)  # restored afterwards

    def test_restores_io_on_error(self):
        from threedub.tui.printer_service import TuiPrinterIO

        svc = self._service()
        original = svc.printer.io

        def boom(step_timeout=None):
            raise RuntimeError("fail")

        svc.printer.calibrate = boom
        with self.assertRaises(RuntimeError):
            svc.calibrate(TuiPrinterIO())
        self.assertIs(svc.printer.io, original)


class ServicePrintFileTests(TestCase):
    """PrinterService.print_file: .gcode is translated+encrypted, .3w sent raw."""

    GCODE = os.path.join(os.path.dirname(__file__), "files", "tube_cura.gcode")

    def _service(self):
        from threedub.tui.printer_service import PrinterService

        svc = PrinterService("/dev/null", "davincimini")
        svc.printer.connect = lambda *a, **k: _FakeConn()  # type: ignore[assignment]
        return svc

    def test_gcode_is_translated_and_encrypted_then_uploaded(self):
        svc = self._service()
        recorded = {}

        def fake_print_data(filename, data=None, savetosd=False, progress=None):
            recorded["data"] = data
            if progress:
                progress(1, 1)

        svc.printer.print_data = fake_print_data
        calls = []
        svc.print_file(self.GCODE, progress=lambda d, t: calls.append((d, t)))
        # A .gcode must be encoded to bytes before upload (not passed through raw).
        self.assertIsInstance(recorded["data"], bytes)
        self.assertGreater(len(recorded["data"]), 0)
        self.assertTrue(calls)

    def test_3w_is_sent_without_re_encoding(self):
        import tempfile

        svc = self._service()
        recorded = {"data": "sentinel"}
        svc.printer.print_data = lambda filename, data=None, **k: recorded.update(
            data=data
        )
        with tempfile.NamedTemporaryFile(suffix=".3w", delete=False) as f:
            f.write(b"already encrypted .3w bytes")
            path = f.name
        try:
            svc.print_file(path)
            # .3w => print_data receives data=None and reads the file itself.
            self.assertIsNone(recorded["data"])
        finally:
            os.unlink(path)
