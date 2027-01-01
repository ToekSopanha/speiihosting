"""Small operating-system helpers shared by every module."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def add_bundled_tools() -> None:
    """Let projects use the Node.js inside the desktop app when the computer has none."""
    node = Path(sys.prefix) / "speii-bin/node"
    folder = str(node if os.name == "nt" else node / "bin")
    path = os.environ.get("PATH", "")
    if os.path.isdir(folder) and folder not in path.split(os.pathsep):
        # Last, so the version a developer chose for themselves still wins.
        os.environ["PATH"] = os.pathsep.join(filter(None, [path, folder]))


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
