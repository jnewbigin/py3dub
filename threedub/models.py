import logging
import re
from io import BytesIO
from string import Formatter

from .bases import ModelTranslator
from .gcode import GCodeComment, GCodeStatement

log = logging.getLogger(__name__)

# Layer-boundary markers emitted by the various slicers. Each marks the start
# of a new layer; we translate them all into the XYZ-native
# "; Layer: N, region: 0" form that the Da Vinci firmware understands.
_LAYER_BOUNDARY_RES = [
    re.compile(r"^;\s*LAYER_CHANGE\b", re.IGNORECASE),  # Slic3r/PrusaSlicer/SuperSlicer
    re.compile(r"^;\s*LAYER:\s*\d+", re.IGNORECASE),  # Cura
    re.compile(r"^;\s*Layer:\s*\d+", re.IGNORECASE),  # already XYZ-native
]

# Slicer progress codes: "M73 P<percent> R<remaining>" (normal mode) and
# "M73 Q<percent> S<remaining>" (silent mode). Captures the percent after P/Q.
_M73_PROGRESS_RE = re.compile(r"^M73\b.*?\b[PQ](\d+)", re.IGNORECASE)


class XYZProgressTranslator:
    """
    Shared translation logic for XYZ Da Vinci models.

    Print progress reported by these printers is driven by inline
    "; Layer: N, region: 0" comments counted against the "total_layers" header
    value. The firmware ignores the M73 progress codes that modern slicers emit.

    The firmware quantizes the reported percentage into roughly nine coarse
    buckets (~11% each) regardless of how many markers the file contains -- this
    was confirmed on hardware: 81 markers and 101 markers both produced ~9
    buckets, and the reported value skips intermediate percentages entirely. So
    we cannot make the bar finer from the file side; that ceiling is in firmware.

    What we *can* control is what those buckets track. The firmware only counts
    markers against total_layers -- it does not care whether they map to real
    layers -- so when the slicer provides M73 progress codes we emit one marker
    per M73 percent step. M73 steps are spaced proportionally to TIME, so the
    buckets land near the true elapsed-time fraction and the firmware's
    "elapsed * (100 - pct) / pct" estimate stays accurate on average (it still
    sawtooths between buckets; that is unavoidable). Without M73 we fall back to
    one marker per physical layer.

    Trade-off: in M73 mode total_layers becomes the progress-step count (~100),
    not the physical layer count. Harmless here -- the Mini W has no display and
    the only consumer is the status percentage -- but a "layer X/Y" readout on
    other models would show the synthetic step count.
    """

    def translate(self, gcode, meta):
        layers = self.inject_layer_markers(gcode)
        if layers:
            # Keep the header denominator in lock-step with the markers we
            # actually emitted so the progress display reaches 100%.
            meta["total_layers"] = layers
        self.translate_headers(gcode, meta)
        self.translate_gcode(gcode, meta)

    @staticmethod
    def _statement_text(code):
        if isinstance(code, GCodeComment):
            return code.line
        if isinstance(code, GCodeStatement):
            return code.statement
        return None

    @staticmethod
    def _is_layer_boundary(text):
        return any(r.match(text) for r in _LAYER_BOUNDARY_RES)

    @staticmethod
    def _m73_percent(text):
        match = _M73_PROGRESS_RE.match(text)
        return int(match.group(1)) if match else None

    def inject_layer_markers(self, gcode):
        """
        Inject XYZ-native "; Layer: N, region: 0" progress markers and return how
        many were emitted (this becomes total_layers).

        Prefers time-proportional markers derived from M73 progress codes; falls
        back to one marker per slicer layer boundary when the source has no M73.

        Markers are emitted as statements (not comments) so they stay in the
        gcode body rather than leaking into the encrypted file header.
        """
        count = self._inject_m73_markers(gcode)
        if count is None:
            count = self._inject_layer_boundary_markers(gcode)
        return count

    def _inject_m73_markers(self, gcode):
        """
        Emit one marker per increasing M73 percent step (time-proportional).
        Returns the marker count, or None if the source has no M73 progress codes
        (so the caller can fall back to per-layer markers).
        """
        if not any(
            self._m73_percent(text) is not None
            for text in map(self._statement_text, gcode.statements)
            if text is not None
        ):
            return None

        count = 0
        last_pct = -1
        statements = []
        for code in gcode.statements:
            text = self._statement_text(code)
            if text is not None and self._is_layer_boundary(text):
                # Drop pre-existing layer markers so re-translating an already
                # converted file does not double-count alongside the M73 markers.
                continue
            if text is not None:
                pct = self._m73_percent(text)
                if pct is not None and pct > last_pct:
                    count += 1
                    statements.append(
                        GCodeStatement("; Layer: {}, region: 0".format(count))
                    )
                    last_pct = pct
            statements.append(code)
        gcode.statements = statements
        return count

    def _inject_layer_boundary_markers(self, gcode):
        """
        Replace each slicer layer-boundary marker with an XYZ-native
        "; Layer: N, region: 0" marker, numbered from 1. Returns the count.
        """
        count = 0
        statements = []
        for code in gcode.statements:
            text = self._statement_text(code)
            if text is not None and self._is_layer_boundary(text):
                count += 1
                statements.append(
                    GCodeStatement("; Layer: {}, region: 0".format(count))
                )
            else:
                statements.append(code)
        gcode.statements = statements
        return count

    def translate_headers(self, gcode, meta):
        names = [
            n[1] for n in Formatter().parse(self.header_template) if n[1] is not None
        ]
        for name in names:
            if name not in meta:
                default = self.defaults.get(name)
                log.warning(
                    "GCode header value '%s' not found; default '%s' used",
                    name,
                    default,
                )
                meta[name] = default

        header = self.header_template.format(**meta)
        comments = []
        for line in BytesIO(header.encode()):
            comments.append(GCodeComment(line.decode().strip()))
        # gcode.gcode drops the source slicer's comment header but keeps the
        # body (including the layer markers we injected above as statements).
        gcode.statements = comments + gcode.gcode

    def translate_gcode(self, gcode, meta):
        """
        Fix up gcode to work with the Da Vinci.
        Particularly, translate G0 from Cura to G1.
        """
        for code in gcode.statements:
            if not hasattr(code, "statement"):
                continue
            if code.statement.startswith("G0 "):
                # DaVinci can't use G0's (Cura),
                # so we make these G1's
                code.statement = code.statement.replace("G0 ", "G1 ")


class DaVinciJr10(XYZProgressTranslator, ModelTranslator):
    model = "davincijr"
    description = "XYZPrinting Da Vinci Jr. 1.0"
    defaults = {
        "filename": "test.gcode",
        "total_filament": 1,
        "print_time": 1,
        "total_layers": 1,
    }
    header_template = """\
; filename = {filename}
; print_time = {print_time}
; machine = daVinciJR10
; filamentid = 50,50
; layer_height = 0.10
; fill_density = 0.00
; raft_layers = 0
; support_material = 0
; support_material_extruder = 1
; support_density = 0.0
; shells = 1
; speed = 10
; brim_width = 0
; total_layers = {total_layers}
; version = 15062609
; total_filament = {total_filament}
; nozzle_diameter = 0.40
; extruder_filament = 1.00:0.00
; dimension = 1.00:1.00:1.00
; extruder = 1
"""


class DaVinciMiniW(XYZProgressTranslator, ModelTranslator):
    model = "davincimini"
    description = "XYZPrinting Da Vinci Mini W"
    defaults = {
        "filename": "test.gcode",
        "total_filament": 1,
        "print_time": 5801,
        "print_time_silent": 8632,
        "total_layers": 1,
    }
    header_template = """\
; filename = {filename}
; print_time = {print_time}
; print_time = {print_time_silent}
; machine = dv1MW0A000
; facets = 60596
; total_layers = {total_layers}
; version = 17120809
; total_filament = {total_filament}
; nozzle_diameter = 0.40
; layer_height = 0.30
; support_material = 1
; support_material_threshold = 45
; support_material_interface_layers = 1
; support_material_extruder = 1
; extruder_filament = 5450.46:0.00
; extruder = 1
; filamentid = 50,50,
; materialid = 0,
; fill_density = 0.10
; raft_layers = 0
; support_density = 0.15
; shells = 2
; speed = 35.000
; brim_width = 0.000
; dimension = 41.39:40.31:34.85
; fill_pattern = rectilinear
; perimeter_speed = 15.000
; small_perimeter_speed = 10.000
; bridge_speed = 10.000
; travel_speed = 100.000
; retract_speed = 15
; retract_length = 4.000
; first_layer_speed = 5.000
; Call_From_APP = XYZware 2.1.27.3
; speed_limit_open = 1
; Total computing time = 0.000 sec.
; threads = 1
"""
