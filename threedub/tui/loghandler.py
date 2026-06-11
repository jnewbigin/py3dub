"""A logging.Handler that feeds the dashboard log panel.

Records from the ``threedub`` logger (printer activity, status transitions,
errors) are formatted and posted to the app as LogLine messages. We attach to
the ``threedub`` logger with propagate disabled so these records do not also hit
the root stderr handler, which would corrupt the full-screen terminal display.
"""

import logging

from .messages import LogLine


class TextualLogHandler(logging.Handler):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"
            )
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.app.post_message(LogLine(self.format(record), record.levelno))
        except Exception:  # never let logging break the UI
            pass
