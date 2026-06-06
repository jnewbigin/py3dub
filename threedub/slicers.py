import re

from .bases import Slicer
from .gcode import GCodeFile

_DURATION_UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """
    Convert a Slic3r/SuperSlicer time estimate such as "1h 17m 59s" (or
    "1d 2h 3m 4s") into whole seconds.
    """
    seconds = 0
    for value, unit in re.findall(r"(\d+)\s*([dhms])", text):
        seconds += int(value) * _DURATION_UNITS[unit]
    return seconds


def leading_number(text, default="1"):
    """
    Extract the leading numeric value from a header value, e.g. "599.7mm
    (1.4cm3)" -> "599.7".
    """
    match = re.match(r"[\d.]+", text.strip())
    return match.group(0) if match else default


class Slic3r(Slicer):
    name = "slic3r"
    description = "Slic3r / PrusaSlicer / SuperSlicer"

    def detect(self, gcode):
        """
        Detected when the generator banner names a Slic3r-family slicer, or
        the file uses the "filament_used =" header convention.
        """
        for stmt in gcode.headers:
            line = stmt.line
            if "Slic3r" in line or "SuperSlicer" in line or "PrusaSlicer" in line:
                return True
            elif "filament_used =" in line:
                return True
        return False

    def header_values(self, gcode):
        """
        Return all header values that could
        be extracted from the file.
        """
        values = {}
        for cmt in gcode.headers:
            string = cmt.line.strip("; ")
            # Slic3r splits on =
            parts = [s.strip() for s in string.split("=", 1)]
            if len(parts) > 1:
                values[parts[0]] = parts[1]
        return values

    def metadata(self, gcode):
        info = self.header_values(gcode)
        meta = {}

        # SuperSlicer/PrusaSlicer use "filament used [mm]"; older Slic3r uses
        # "filament used".
        filament = info.get("filament used [mm]") or info.get("filament used")
        if filament:
            meta["total_filament"] = leading_number(filament)

        # Layer count, used as the denominator for the progress display. The
        # model translator overrides this with the count of markers it actually
        # injects, but provide it as a fallback.
        if "total layers count" in info:
            meta["total_layers"] = leading_number(info["total layers count"])

        # Print-time estimates feed the time-remaining display. The .3w header
        # carries two values (normal/silent print modes).
        normal = info.get("estimated printing time (normal mode)")
        silent = info.get("estimated printing time (silent mode)")
        if normal:
            meta["print_time"] = parse_duration(normal)
        if silent:
            meta["print_time_silent"] = parse_duration(silent)
        elif normal:
            meta["print_time_silent"] = parse_duration(normal)

        return meta


class XYZSlicer(Slicer):
    name = "xyz"
    description = "XYZ"

    def detect(self, gcode):
        """
        Look for 'total_filament'
        """
        for stmt in gcode.headers:
            if "total_filament" in stmt.line:
                return True
        return False

    def header_values(self, gcode: GCodeFile):
        """
        Return all header values that could
        be extracted from the file.
        """
        values = {}
        for cmt in gcode.headers:
            string = cmt.line.strip("; ")
            # XYZ splits on =
            parts = [s.strip() for s in string.split("=", 1)]
            if len(parts) > 1:
                values[parts[0]] = parts[1]
        return values

    def metadata(self, gcode):
        info = self.header_values(gcode)
        meta = {}
        filament = info.get("total_filament", "1").split()[0]
        if filament.endswith("mm"):
            filament = filament.replace("mm", "")
        meta["total_filament"] = filament
        return meta


class Cura(Slicer):
    name = "cura"
    description = "Ultimaker Cura"

    def detect(self, gcode):
        """
        Slic3r is detected if comments use filament_used =
        or contain "Slic3r"
        """
        for stmt in gcode.headers:
            if "Filament used:" in stmt.line:
                return True
        return False

    def header_values(self, gcode):
        """
        Return all header values that could
        be extracted from the file.
        """
        values = {}
        for cmt in gcode.headers:
            string = cmt.line.strip("; ")
            # Cura splits on :
            parts = [s.strip() for s in string.split(":", 1)]
            if len(parts) > 1:
                values[parts[0]] = parts[1]
        return values

    def metadata(self, gcode):
        info = self.header_values(gcode)
        meta = {}
        filament = info.get("Filament used", "1").split()[0]
        if filament.endswith("m"):
            filament = filament.replace("m", "")
            filament = "{:.1f}".format(float(filament) * 1000.0)
        meta["total_filament"] = filament
        return meta
