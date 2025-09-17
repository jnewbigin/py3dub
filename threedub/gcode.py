import logging
import os
from io import BytesIO

log = logging.getLogger(__name__)


class GCodeBlankLine(object):
    def __str__(self):
        return ""


class GCodeTranslations(object):
    @classmethod
    def translate_davincijr10(cls, gcode, keywords):
        newcode = []
        for code in gcode:
            if not hasattr(code, "statement"):
                newcode.append(code)
                continue
            if code.statement.startswith("G0 "):
                # DaVinci doesn't use G0 so we make them G1
                statement = code.statement.replace("G0 ", "G1 ")
            else:
                statement = code.statement
            newcode.append(GCodeStatement(statement))
        return newcode


class GCodeComment(object):
    @classmethod
    def from_string(cls, string : str):
        return cls(string)

    def __init__(self, line : str):
        self.line = line

    def __str__(self):
        return self.line


class GCodeStatement(object):
    @classmethod
    def from_string(cls, string):
        return cls(string)

    def __init__(self, statement):
        self.statement = statement

    def __str__(self):
        return self.statement


class GCodeFile(object):
    @classmethod
    def from_file(cls, path):
        with open(path, "r", encoding='utf-8') as f:
            return cls.from_string(f.read())

    @classmethod
    def from_string(cls, string : str):
        gcode = []
        for line in BytesIO(string.encode()):
            line = line.strip()
            if not line:
                gcode.append(GCodeBlankLine())
                continue
            if line.startswith(";".encode()):
                gcode.append(GCodeComment.from_string(line.decode()))
            elif line:
                gcode.append(GCodeStatement.from_string(line))
        return cls(gcode)

    def __init__(self, statements):
        self.statements = statements

    @property
    def headers(self) -> list[GCodeComment]:
        return [code for code in self.statements if isinstance(code, GCodeComment)]

    @property
    def gcode(self) -> list[GCodeStatement | str]:
        return [code for code in self.statements if not isinstance(code, GCodeComment)]

    @property
    def text(self):
        """
        Return the content of the GCode file as a string.
        """
        statements = []
        for s in self.statements:
            if isinstance(s, GCodeComment):
                s = s.line
            elif isinstance(s, GCodeStatement):
                s = s.statement
            else:
                s = str(s)

            if not isinstance(s, str):
                s = s.decode()

            statements.append(s)

        r = os.linesep.join(statements)
        return r

    @property
    def header_text(self):
        """
        Return the headers of the file as a string.
        """
        r = []
        for code in self.headers:
            r.append(code.line.decode())

        return os.linesep.join(r)

    @property
    def gcode_text(self):
        """
        Return the gcode statements of the file as a string.
        """
        return os.linesep.join(map(str, self.gcode))

    def write(self, path):
        log.debug("Writing output file: {}".format(path))
        with open(path, "w") as f:
            for item in self.statements:
                f.write(str(item))
                f.write(os.linesep)
