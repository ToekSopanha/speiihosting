"""Small operating-system helpers shared by every module."""

from __future__ import annotations

import os
import subprocess
import sys


def quiet() -> dict:
    """Keep helper commands from flashing a console window on Windows."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def stay_awake(enabled: bool) -> None:
    """Ask Windows not to sleep while the calling thread runs; a no-op elsewhere."""
    if sys.platform == "win32":
        import ctypes

        continuous, system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(
            continuous | (system_required if enabled else 0)
        )
