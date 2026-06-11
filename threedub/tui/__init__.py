"""Turbo Vision style terminal GUI for threedub.

Textual is imported lazily inside run() so the rest of the CLI works even when
Textual is not installed.
"""


def run(device: str = "/dev/ttyACM0", model: str = "davincimini") -> int:
    from .app import ThreeDubApp

    ThreeDubApp(device, model).run()
    return 0
