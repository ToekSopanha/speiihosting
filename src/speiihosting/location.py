"""Where SpeiiHosting keeps hosted copies, settings and saved data.

The usual place is ~/.speiihosting. When the user chose another folder, a small
file in the usual place says where it is, so every part of SpeiiHosting finds it.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from . import startup
from .config import SpeiiError
from .process import stop_daemon
from .storage import HOME_VARIABLE, POINTER, Store, default_home, write_json

NAME = "SpeiiHosting"
# Made again wherever SpeiiHosting runs.
TEMPORARY = {
    "daemon.lock",
    "locks",
    "logs",
    "nginx",
    "pids",
    "quick-tunnel.yml",
    "runtime.json",
    "startup.py",
    "startup.xml",
    "state.lock",
    POINTER,
}


def is_data_folder(path: Path) -> bool:
    return any((path / name).is_file() for name in ("services.json", "config.json", "install-id"))


def remote(path: Path) -> bool:
    """A folder on another computer. Databases and file locks do not work there."""
    if os.name != "nt":
        return False
    import ctypes

    return str(path).startswith("\\\\") or (ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4)


def problem(path: Path) -> str | None:
    """Why hosting does not work from this folder."""
    if os.name == "nt" and not str(path).isascii():
        return (
            "The web server cannot use a folder whose path has letters other than English ones. "
            "Choose another folder, for example C:\\Hosting."
        )
    if any(character in str(path) for character in "$\n\r"):
        return "The folder's path has a character that the web server cannot use."
    return None


def target(folder: Path) -> Path:
    """The folder that would be used after the user picked this one. Changes nothing."""
    folder = folder.expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise SpeiiError("That folder does not exist. Choose a folder on this computer.")
    if remote(folder) or remote(folder.resolve()):
        raise SpeiiError("That folder is on another computer. Choose one on this computer's disk.")
    folder = folder.resolve()
    path = folder
    if not is_data_folder(folder) and folder.name.lower() not in {NAME.lower(), ".speiihosting"}:
        path = folder / NAME
    if reason := problem(path):
        raise SpeiiError(reason)
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        synced = os.environ.get(variable)
        if synced and path.is_relative_to(Path(synced).resolve()):
            raise SpeiiError(
                "OneDrive syncs that folder, which can break databases. Choose another."
            )
    if path.exists() and not is_data_folder(path) and path != default_home():
        if not path.is_dir() or any(path.iterdir()):
            raise SpeiiError(f"{path} already has other files. Choose another folder.")
    try:
        with tempfile.TemporaryFile(dir=path if path.is_dir() else folder):
            pass
    except OSError:
        raise SpeiiError("SpeiiHosting may not write in that folder. Choose another.") from None
    if shutil.disk_usage(folder).free < 1_000_000_000:
        raise SpeiiError("That disk has less than 1 GB of free space. Choose another.")
    return path


def can_change(store: Store) -> bool:
    return not os.environ.get(HOME_VARIABLE) and not store.services()


def move(store: Store, folder: Path) -> Store:
    """Use another data folder. Installed projects hold full paths, so there may be none."""
    if not can_change(store):
        raise SpeiiError("Choose the data folder before you add projects. Remove them first.")
    old, new = store.home, target(folder)
    if new == old:
        return store
    stop_daemon(store)
    registered = startup.installed()
    # A folder that SpeiiHosting used before keeps its own settings and projects.
    fresh = not is_data_folder(new)
    made = not new.exists()
    copied: list[Path] = []
    try:
        new.mkdir(parents=True, exist_ok=True, mode=0o700)
        if fresh:
            for item in sorted(old.iterdir()):
                if item.name in TEMPORARY:
                    continue
                copied.append(item)
                if item.is_dir():
                    shutil.copytree(item, new / item.name, symlinks=True, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, new / item.name)
        moved = Store(new)
        if fresh:
            # Also takes along a token that is kept in the system's keyring.
            moved.save_settings(store.settings())
        moved.services()
        point_to(new)
    except BaseException:
        if made:
            shutil.rmtree(new, ignore_errors=True)
        elif fresh:
            for item in new.iterdir():
                shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink()
        raise
    if registered:
        # It starts the supervisor with the full path of the data folder.
        startup.configure(moved, True)
    for item in copied:
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)
    return moved


def point_to(home: Path) -> None:
    pointer = default_home() / POINTER
    if home == default_home():
        pointer.unlink(missing_ok=True)
    else:
        write_json(pointer, {"home": str(home)})
