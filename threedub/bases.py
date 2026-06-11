from typing import ClassVar, List, Protocol, Type


class ModelTranslator(Protocol):
    model: ClassVar[str]
    description: ClassVar[str]

    @classmethod
    def implementations(cls) -> List[Type["ModelTranslator"]]:
        return [c for c in cls.__subclasses__() if c is not cls]

    def translate(self, gcode, data): ...


class Slicer(Protocol):
    model: ClassVar[str]
    description: ClassVar[str]

    @classmethod
    def implementations(cls):
        return [c for c in cls.__subclasses__() if c is not cls]

    def detect(self, gcode):
        return True

    def metadata(self, gcode):
        """
        Return all translated header values that could
        be extracted from the file.
        """
        ...


class PrinterInterface(Protocol):
    @classmethod
    def implementations(cls):
        return [c for c in cls.__subclasses__() if c is not cls]

    @classmethod
    def model_handler(cls, model):
        for subcls in cls.implementations():
            if subcls.name == model:
                return subcls
        return None

    def status(cls):
        """
        Get printer status
        """
        ...

    def print_file(self, path):
        """
        Print the given data file
        """
        with open(path, "rb") as f:
            self.print_data(path, f.read())

    def print_data(self, filename, data, savetosd=False, progress=None):
        """
        Print the given data
        """
        ...
