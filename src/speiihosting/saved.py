"""Files an app writes next to its own code, such as app.db or uploads/.

Every update starts from a fresh copy of the project folder. Without this, that
copy would take the place of what visitors saved.
"""

from __future__ import annotations

import os
import shutil
import stat
from functools import partial
from pathlib import Path, PurePosixPath

from .config import SpeiiError
from .projects import EXCLUDED
from .storage import patiently, read_json, write_json

# Written into each release before it starts: what it held before the app ran.
RECORD = ".speiihosting-files.json"
DATABASES = {".db", ".db3", ".sqlite", ".sqlite3", ".duckdb"}
# Files that belong to the database with the same name, and only work with it.
COMPANIONS = ("-wal", "-shm", "-journal", ".wal")
# For releases made before RECORD existed.
UPLOADS = {"upload", "uploads", "media", "storage", "instance"}
# A newer version of these always wins: it is the update.
CODE = set(
    ".py .js .mjs .cjs .jsx .ts .tsx .css .scss .less .html .htm .vue .svelte .astro .map .php "
    ".rb .go .java .rs .sh .bat .ps1 .md .toml .yml .yaml .lock".split()
)
CODE_NAMES = {"package.json", "package-lock.json", "tsconfig.json", "jsconfig.json"}
# Left over from the process that wrote them, and wrong for the next one.
LEFTOVERS = (".pyc", ".pid", ".sock", ".tsbuildinfo")
# Folders that build tools fill, also while the app runs.
TOOLS = {".next", ".output", ".svelte-kit", ".astro", ".angular"}
BUILDS = {"dist", "build", "out"}


def is_code(name: str) -> bool:
    path = PurePosixPath(name)
    return path.suffix.lower() in CODE or path.name in CODE_NAMES or path.name.startswith(".env")


def is_database(path: Path) -> bool:
    if path.suffix.lower() in DATABASES:
        return True
    with path.open("rb") as handle:
        return handle.read(16) == b"SQLite format 3\0"


def signature(info: os.stat_result) -> list[int]:
    return [info.st_size, info.st_mtime_ns]


def scan(root: Path) -> dict[str, os.stat_result]:
    """The plain files of a release. A folder that cannot be read is an error, not empty."""

    def failed(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error

    files = {}
    for current, directories, names in os.walk(root, onerror=failed):
        directories[:] = [name for name in directories if name not in EXCLUDED]
        for name in names:
            path = Path(current) / name
            if name == RECORD or name.endswith(LEFTOVERS):
                continue
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode):
                files[path.relative_to(root).as_posix()] = info
    return files


def record(root: Path, fresh: bool = False) -> None:
    """Remember a release as it is before its app runs.

    fresh: it does not hold what the release before it had saved.
    """
    files = {name: signature(info) for name, info in scan(root).items()}
    write_json(root / RECORD, {"files": files, "fresh": fresh}, durable=False)


def is_fresh(root: Path) -> bool:
    return bool(read_json(root / RECORD, {}).get("fresh"))


def known_files(root: Path) -> dict[str, list[int]] | None:
    value = read_json(root / RECORD, None)
    return None if value is None else value["files"]


def together(files: dict[str, os.stat_result]) -> list[set[str]]:
    """Groups of files that are one database."""
    groups: dict[str, set[str]] = {}
    for name in files:
        for suffix in COMPANIONS:
            main = name.removesuffix(suffix)
            if main != name and main in files:
                groups.setdefault(main, {main}).add(name)
    # LevelDB, which browsers and some bots use, is a whole folder.
    for name in files:
        folder, _, last = name.rpartition("/")
        if last == "CURRENT" and folder:
            inside = {other for other in files if other.startswith(f"{folder}/")}
            if any(other.startswith(f"{folder}/MANIFEST-") for other in inside):
                groups[folder] = inside
    return list(groups.values())


def saved(root: Path) -> set[str]:
    """What the app itself created or changed in a release."""
    files, known = scan(root), known_files(root)
    groups = together(files)
    companions = {name for group in groups for name in group if name.endswith(COMPANIONS)}
    found = set()
    for name, info in files.items():
        path = PurePosixPath(name)
        database = path.suffix.lower() in DATABASES
        if not database and TOOLS & set(path.parts):
            continue
        # Only reading a database already makes an empty -wal and a -shm.
        if name in companions and (name.endswith("-shm") or not info.st_size):
            continue
        if known is None:
            changed = database or bool(UPLOADS & {part.lower() for part in path.parts[:-1]})
        else:
            changed = known.get(name) != signature(info)
        if changed:
            found.add(name)
    for group in groups:
        if group & found:
            found |= group
    return found


def size(root: Path) -> int:
    """Bytes the app saved in a release."""
    total = 0
    for name in saved(root) if root.is_dir() else ():
        try:
            total += (root / name).stat().st_size
        except FileNotFoundError:
            pass
    return total


def carry(old: Path, new: Path, *, move: bool = False) -> list[str]:
    """Bring what the app saved in one release into another.

    Returns the saved files that took the place of one the user had changed in
    the project folder.
    """
    known = known_files(old) or {}
    replaced = []
    name = ""
    try:
        names = saved(old)
        for name in sorted(names):
            # Remove a whole database first, so that no part of another one stays.
            folder, _, last = name.rpartition("/")
            leveldb = last.startswith("MANIFEST-") and f"{folder}/CURRENT" in names
            if leveldb and (new / folder).is_dir():
                shutil.rmtree(new / folder)
            parts = [new / (name + suffix) for suffix in COMPANIONS]
            parts = [path for path in parts if path.is_file()]
            if parts and is_database(old / name):
                for path in parts:
                    path.unlink()
        for name in sorted(names):
            target = new / name
            exists = target.is_file()
            if is_code(name) and (
                exists or name in known or BUILDS & set(PurePosixPath(name).parts[:-1])
            ):
                continue
            if exists and known.get(name) != signature(target.stat()):
                replaced.append(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            # On Windows a virus scanner can hold a file for a moment.
            place = os.replace if move else shutil.copy2
            patiently(partial(place, old / name, target))
    except OSError as error:
        reason = error.strerror or type(error).__name__
        raise SpeiiError(f"Could not keep what your app saved ({name}): {reason}.") from error
    return replaced


def put_aside(live: Path, aside: Path) -> None:
    """Keep what a removed app saved, for when it is hosted again."""
    if not live.is_dir() or not saved(live):
        return
    if aside.exists():
        shutil.rmtree(aside)
    aside.mkdir(mode=0o700)
    if (live / RECORD).is_file():
        shutil.copy2(live / RECORD, aside / RECORD)
    carry(live, aside, move=True)
    if not any(path.name != RECORD for path in aside.iterdir()):
        shutil.rmtree(aside)


def prepare_rollback(candidate: Path) -> None:
    """Take old saved files out of a copy of the previous release.

    The newest ones follow. A photo that a visitor deleted must not come back.
    """
    value = read_json(candidate / RECORD, None)
    if value is None:
        return
    for name in saved(candidate) - value["files"].keys():
        if not is_code(name):
            (candidate / name).unlink(missing_ok=True)
    write_json(candidate / RECORD, {**value, "fresh": False}, durable=False)


def sentence(names: list[str]) -> str:
    """app.db / app.db and notes.json / app.db and 3 more files"""
    if len(names) < 3:
        return " and ".join(names)
    return f"{names[0]} and {len(names) - 1} more files"
