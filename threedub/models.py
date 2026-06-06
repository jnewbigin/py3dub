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


class XYZProgressTranslator:
    """
    Shared translation logic for XYZ Da Vinci models.

    The on-screen print progress on these printers is driven by inline
    "; Layer: N, region: 0" comments counted against the "total_layers" header
    value -- not by the M73 progress codes that modern slicers emit. This mixin
    rewrites whatever layer markers the source slicer used into that form and
    sets total_layers to match, so progress is reported during the print.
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

    def inject_layer_markers(self, gcode):
        """
        Replace each slicer layer-boundary marker with an XYZ-native
        "; Layer: N, region: 0" marker, numbered from 1. Returns the number of
        layers found.

        Markers are emitted as statements (not comments) so they stay in the
        gcode body rather than leaking into the encrypted file header.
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
