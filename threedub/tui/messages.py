"""Textual messages used to marshal worker-thread results back to the UI."""

from textual.message import Message


class StatusUpdated(Message):
    """A fresh status snapshot (or an error) from the status poller."""

    def __init__(self, snapshot: "dict | None", error: "str | None" = None) -> None:
        super().__init__()
        self.snapshot = snapshot
        self.error = error


class UploadProgress(Message):
    """Progress of a print upload: `done` of `total` chunks sent."""

    def __init__(self, done: int, total: int) -> None:
        super().__init__()
        self.done = done
        self.total = total


class OpFinished(Message):
    """A printer operation completed successfully."""

    def __init__(self, name: str, detail: str = "") -> None:
        super().__init__()
        self.name = name
        self.detail = detail


class OpFailed(Message):
    """A printer operation raised an error."""

    def __init__(self, name: str, error: str) -> None:
        super().__init__()
        self.name = name
        self.error = error


class ConsoleLine(Message):
    """A line of output from the printer console (future console screen)."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class LogLine(Message):
    """A formatted log record to append to the dashboard log panel."""

    def __init__(self, text: str, levelno: int = 20) -> None:
        super().__init__()
        self.text = text
        self.levelno = levelno


class CalibrateOutput(Message):
    """A chunk of calibration transcript text (worker -> calibrate dialog)."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class CalibratePrompt(Message):
    """A physical-step confirm() is pending; show it and enable Continue."""

    def __init__(self, prompt: "str | None") -> None:
        super().__init__()
        self.prompt = prompt


class CalibrateFinished(Message):
    """Calibration worker ended; error is None on success else the message."""

    def __init__(self, error: "str | None" = None) -> None:
        super().__init__()
        self.error = error
