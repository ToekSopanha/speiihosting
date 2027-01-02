from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from collections.abc import Iterator
from itertools import islice
from pathlib import Path

from . import packages
from .config import Service, SpeiiError, valid_name

try:
    import tomllib
except ImportError:
    import tomli as tomllib


# A start command that needs Python, such as "python app.py".
PYTHON_COMMAND = re.compile(r"\b(python3?|flask|uvicorn|gunicorn|waitress-serve|streamlit)\b")
EXCLUDED = {
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".github",
    ".svn",
    "tmp",
    ".cache",
    ".turbo",
    ".nuxt",
    ".angular",
    ".parcel-cache",
    ".DS_Store",
}
# Where build tools put finished pages.
OUTPUTS = {"dist", "build", "out", ".output"}


def manifest(path: Path) -> dict:
    try:
        return json.loads((path / "package.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as error:
        raise SpeiiError(f"Invalid package.json in {path}: {error}") from error


def project_name(source: Path, explicit: str | None, port: int | None = None) -> str:
    if explicit:
        return valid_name(explicit)
    name = manifest(source).get("name")
    if not name and (source / "pyproject.toml").exists():
        try:
            data = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))
            name = data.get("project", {}).get("name") or data.get("tool", {}).get(
                "poetry", {}
            ).get("name")
        except (ValueError, OSError) as error:
            raise SpeiiError(f"Invalid pyproject.toml: {error}") from error
    name = name or source.name or f"backend-{port}"
    name = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.split("/")[-1]).strip("-_")[:63]
    return valid_name(name or f"backend-{port or 'app'}")


# Never copied into a public web root, even when the project folder itself is served.
PRIVATE_FILES = (
    ".*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.sqlite",
    "*.sqlite3",
    "*.db",
    "*.sql",
    "*.bak",
    "*credential*.json",
    "*service-account*.json",
    "*service_account*.json",
    "*firebase-adminsdk*.json",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "composer.json",
    "composer.lock",
    "requirements*.txt",
    "pyproject.toml",
    "speiihosting.toml",
    "dockerfile*",
    "docker-compose*",
    "compose.y*ml",
)
# Code and settings for a server. A website does not run them, so a visitor would get the
# code itself, often with a password in it. Nginx refuses these names too: see render_site.
BACKUP = r"(~|\.(old|orig|save|bak|dist))"
SERVER_CODE = (
    r"\.(php.?|phtml|phar|inc|py[cow]|rb|erb|jsp|java|aspx?|ashx"
    r"|cs|cshtml|go|cgi|pl|ini|env)"
    rf"{BACKUP}?$|\.py{BACKUP}$|(^|/)web\.config$"
)
# Also private, unless a page runs Python in the browser: see browser_python.
PYTHON_CODE = r"\.py$"
PAGE_TYPES = {".html", ".htm", ".js", ".mjs"}
BROWSER_PYTHON = re.compile(
    r"""<(py|mpy)-(script|config|repl|editor|game|terminal)\b"""
    r"""|\b(loadPyodide|stlite\.mount|Sk\.configure)\s*\(|@stlite/"""
    r"""|<script\b[^>]*\stype\s*=\s*["']?((py|mpy)(-editor|-game)?|text/python3?)["'\s>]""",
    re.IGNORECASE,
)


def has_build(source: Path) -> bool:
    return "build" in manifest(source).get("scripts", {})


def static_candidates(source: Path) -> list[Path]:
    folders = [
        source / "dist",
        source / "build",
        source / "out",
        source / ".output/public",
        *sorted(source.glob("dist/*/browser")),
    ]
    if not has_build(source):
        # A project with a build step keeps its unbuilt source and templates in
        # these folders. Publishing them would expose private files.
        folders += [source / "public", source]
    return [p for p in folders if (p / "index.html").is_file()]


def static_directory(source: Path, override: Path | None = None) -> Path:
    if override:
        path = (source / override).resolve()
        if not (path / "index.html").is_file():
            raise SpeiiError(f"No index.html in {path}.")
        return path
    choices = static_candidates(source)
    if not choices and has_build(source):
        raise SpeiiError(
            "This project must be built before it can be published, and no built "
            "index.html was found. Use --dir to select the build folder."
        )
    if len(choices) != 1:
        raise SpeiiError(
            "Use --dir to select a build folder. Found: "
            + (", ".join(str(p) for p in choices) or "none; build your project first")
        )
    return choices[0]


def shell_command(command: str) -> list[str]:
    return ["cmd.exe", "/d", "/s", "/c", command] if os.name == "nt" else ["/bin/sh", "-c", command]


def base_python() -> str:
    """The console interpreter; autostart runs the windowless pythonw.exe on Windows."""
    path = Path(sys.executable)
    if path.name.lower() == "pythonw.exe" and path.with_name("python.exe").is_file():
        return str(path.with_name("python.exe"))
    return sys.executable


def executable(name: str) -> str:
    value = shutil.which(name)
    if not value:
        raise SpeiiError(f"{name} is required for this project; install it and retry.")
    return value


# app = FastAPI(...), also as app: FastAPI = fastapi.FastAPI(...)
PYTHON_APP = re.compile(r"^(\w+)\s*(?::[^=\n]+)?=\s*(?:\w+\.)?(FastAPI|Flask)\s*\(", re.MULTILINE)
PYTHON_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)", re.MULTILINE)


def python_app(path: Path) -> tuple[str, str, str] | None:
    """A FastAPI or Flask app as (framework, "module:variable", folder to run it from)."""
    names = ("main.py", "app.py", "server.py", "api.py", "wsgi.py")
    files = [path / name for name in names]
    for name in (*names, "__init__.py"):
        files += [*sorted(path.glob(f"*/{name}")), *sorted(path.glob(f"src/*/{name}"))]
    for file in files:
        folder = file.parent.relative_to(path)
        if not file.is_file() or any(
            part in EXCLUDED or part.startswith((".", "test")) for part in folder.parts
        ):
            continue
        # With its own list of packages it is a project of its own.
        if folder.parts and any(
            (file.parent / name).is_file() for name in ("requirements.txt", "pyproject.toml")
        ):
            continue
        code = packages.read_text(file)
        found = PYTHON_APP.search(code)
        if not found:
            continue
        module = ".".join(folder.parts if file.stem == "__init__" else (*folder.parts, file.stem))
        # "import database" next to this file only works when it is run from there.
        beside = {
            item.stem
            for item in file.parent.iterdir()
            if item.suffix == ".py" or (item / "__init__.py").is_file()
        } - {item.stem for item in path.iterdir()}
        if folder.parts and file.stem != "__init__" and beside & set(PYTHON_IMPORT.findall(code)):
            return found[2], f"{file.stem}:{found[1]}", folder.as_posix()
        return found[2], f"{module}:{found[1]}", ""
    return None


def serve_python(framework: str, app: str, folder: str, port: str) -> tuple[list[str], list[str]]:
    if framework == "FastAPI":
        place = ["--app-dir", folder] if folder else []
        address = ["--host", "127.0.0.1", "--port", port]
        return ["{python}", "-m", "uvicorn", app, *place, *address], ["uvicorn"]
    if os.name == "nt":
        start = ["-m", "waitress"]
        if folder:
            start = [
                "-c",
                f"import sys; sys.path.insert(0, {folder!r}); "
                "from waitress.runner import run; run()",
            ]
        return ["{python}", *start, f"--listen=127.0.0.1:{port}", app], ["waitress"]
    place = ["--pythonpath", folder] if folder else []
    return ["{python}", "-m", "gunicorn", app, *place, "--bind", f"127.0.0.1:{port}"], ["gunicorn"]


def detect(service: Service, path: Path) -> tuple[list[str], list[str]]:
    """Return a command and extra Python runtime dependencies."""
    if service.custom_command:
        return shell_command(service.custom_command), []
    package = manifest(path)
    deps = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    port = str(service.port or 8000)
    if package:
        npm = executable("npm")
        if "next" in deps:
            service.framework = "Next.js"
            return [npm, "start", "--", "--hostname", "127.0.0.1", "--port", port], []
        if "nuxt" in deps:
            service.framework = "Nuxt"
            return [executable("node"), ".output/server/index.mjs"], []
        if "start" in package.get("scripts", {}):
            service.framework = "Node.js"
            return [npm, "start"], []
    for filename in ("bot.js", "index.js", "server.js"):
        if (path / filename).is_file():
            service.framework = "Node.js"
            return [executable("node"), filename], []
    if (path / "manage.py").exists():
        modules = list(path.glob("*/wsgi.py"))
        if not modules:
            raise SpeiiError("Cannot locate Django wsgi.py; supply --run.")
        service.framework = "Django"
        module = f"{modules[0].parent.name}.wsgi:application"
        if os.name == "nt":
            return ["{python}", "-m", "waitress", f"--listen=127.0.0.1:{port}", module], [
                "waitress"
            ]
        return ["{python}", "-m", "gunicorn", module, "--bind", f"127.0.0.1:{port}"], ["gunicorn"]
    if (path / "artisan").exists():
        service.framework = "Laravel"
        return [executable("php"), "artisan", "serve", "--host=127.0.0.1", f"--port={port}"], []
    if service.type != "bot" and (found := python_app(path)):
        service.framework = found[0]
        return serve_python(*found, port)
    for filename in (
        ("bot.py", "main.py", "app.py") if service.type == "bot" else ("main.py", "app.py")
    ):
        file = path / filename
        if not file.is_file():
            continue
        code = packages.read_text(file)
        service.framework = "Python"
        for framework in ("FastAPI", "Flask"):
            # Made in another way, for example inside an if block.
            if service.type != "bot" and re.search(rf"\b{framework}\s*\(", code):
                service.framework = framework
                return serve_python(framework, f"{file.stem}:app", "", port)
        return ["{python}", "-u", filename], []
    raise SpeiiError("Could not detect a runnable project. Supply --run 'your command'.")


def ignore(directory: str, names: list[str]) -> set[str]:
    return {
        name
        for name in names
        if name in EXCLUDED
        or name.endswith((".pyc", ".log"))
        or (Path(directory).name == ".next" and name == "cache")
    }


def private_file(name: str, python: bool = False) -> bool:
    """Files that must stay out of a public web root. /.well-known is public by design.

    python: a page runs Python in the browser, so visitors need the .py files.
    """
    lowered = name.lower()
    return lowered != ".well-known" and (
        any(fnmatch.fnmatchcase(lowered, pattern) for pattern in PRIVATE_FILES)
        or re.search(SERVER_CODE, lowered) is not None
        or (not python and re.search(PYTHON_CODE, lowered) is not None)
    )


def pages_in(source: Path, without: Path | None = None) -> Iterator[Path]:
    """The files of a website. without: as in copy_source."""
    seen = 0
    for current, folders, names in os.walk(source):
        folders[:] = [
            name for name in folders if name not in EXCLUDED and Path(current) / name != without
        ]
        yield from (Path(current) / name for name in names)
        seen += len(folders) + len(names)
        if seen > 20_000:  # Someone chose a whole drive.
            break


def has_php(source: Path, without: Path | None = None) -> bool:
    return any(path.suffix.lower() == ".php" for path in pages_in(source, without))


def has_python(source: Path, without: Path | None = None) -> bool:
    return any(path.suffix.lower() == ".py" for path in pages_in(source, without))


def browser_python(source: Path, without: Path | None = None) -> bool:
    """A page runs Python in the visitor's browser, with PyScript, Brython or Pyodide."""
    if not has_python(source, without):
        return False
    pages = (p for p in pages_in(source, without) if p.suffix.lower() in PAGE_TYPES)
    for path in islice(pages, 500):
        try:
            with path.open(encoding="utf-8", errors="ignore") as page:
                if BROWSER_PYTHON.search(page.read(1_000_000)):
                    return True
        except OSError:
            continue
    return False


def fingerprint(service: Service, secrets: Path) -> str:
    """The version in the project folder. An update with the same one changes nothing.

    A build can read the secret settings too, so they are part of it.
    """
    digest = hashlib.sha256(repr([service.custom_command, service.build_command]).encode())
    if secrets.is_file():
        digest.update(secrets.read_bytes())
    rebuilt = service.type == "frontend" and bool(
        service.build_command or has_build(service.source)
    )
    for current, directories, names in os.walk(service.source):
        skipped = ignore(current, [*directories, *names])
        if rebuilt and Path(current) == service.source:
            skipped |= OUTPUTS
        directories[:] = sorted(name for name in directories if name not in skipped)
        for name in sorted(set(names) - skipped):
            path = Path(current) / name
            digest.update(path.relative_to(service.source).as_posix().encode() + b"\0")
            info = path.stat()
            if info.st_size > 8_000_000:
                digest.update(repr((info.st_size, info.st_mtime_ns)).encode())
            else:
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def copy_source(
    source: Path, destination: Path, *, public: bool = False, without: Path | None = None
) -> None:
    """without: a folder inside that belongs to another project."""
    if destination == source or source in destination.parents:
        raise SpeiiError("The hosting data directory must be outside the source project.")

    python = public and browser_python(source, without)

    # Do not follow links to secrets or a recursive parent outside the project.
    def safe_ignore(directory: str, names: list[str]) -> set[str]:
        ignored = ignore(directory, names)
        if public:
            ignored |= {name for name in names if private_file(name, python)}
        if without:
            ignored |= {name for name in names if Path(directory) / name == without}
        for name in set(names) - ignored:
            item = Path(directory) / name
            if item.is_symlink() and item.is_dir():
                raise SpeiiError(f"Directory symlinks are not supported in deployments: {item}")
            if item.is_symlink() and not item.resolve().is_relative_to(source):
                raise SpeiiError(f"Source symlink escapes the project: {item}")
        return ignored

    shutil.copytree(source, destination, ignore=safe_ignore)


def run_build(command: list[str], cwd: Path, log: Path, env: dict | None = None) -> None:
    from .process import run_logged

    if run_logged(command, cwd, log, env) != 0:
        raise SpeiiError(f"Build/dependency command failed. See {log} (speiihos logs).")


def prepare(service: Service, candidate: Path, site: Path, log: Path, install: bool = True) -> None:
    """Build a candidate fully before touching live code or the running process."""
    from .process import environment as process_environment
    from .storage import Store

    store = Store(site.parent.parent, create=False)
    build_env = process_environment(service, candidate, store)
    package = manifest(candidate)
    if package and install:
        if service.strict_dependencies and not (candidate / "package-lock.json").is_file():
            raise SpeiiError(
                "Strict Node installs require package-lock.json; create and review a lockfile first."
            )
        npm = executable("npm")
        run_build(
            [
                npm,
                "ci" if (candidate / "package-lock.json").exists() else "install",
                "--no-audit",
                "--no-fund",
            ],
            candidate,
            log,
            build_env,
        )
    if service.type == "frontend":
        return
    service.command, extras = detect(service, candidate)
    requirements = candidate / (
        "requirements.lock" if (candidate / "requirements.lock").exists() else "requirements.txt"
    )
    pyproject = candidate / "pyproject.toml"
    python_project = (
        "{python}" in service.command
        or requirements.exists()
        or pyproject.exists()
        or bool(service.custom_command and PYTHON_COMMAND.search(service.custom_command))
    )
    listed = requirements.exists() or pyproject.exists()
    if python_project and install and not listed and not service.strict_dependencies:
        found, unknown = packages.needed(candidate, build_env.values())
        extras = [*found, *(name for name in extras if name not in found)]
        if found or unknown:
            from .process import note

            note(
                log,
                "No requirements.txt. "
                f"Installing what your code uses: {', '.join(extras) or 'nothing'}.",
            )
            if unknown:
                note(
                    log,
                    f"Not known: {', '.join(unknown)}. If your project does not start, "
                    "add a requirements.txt file with these packages.",
                )
    if python_project and install and service.strict_dependencies and not requirements.exists():
        raise SpeiiError(
            "Strict Python installs require a pinned requirements.lock or requirements.txt with SHA-256 hashes."
        )
    if python_project and install and (listed or extras or service.custom_command):
        digest = hashlib.sha256(
            (requirements.read_bytes() if requirements.exists() else b"")
            + (pyproject.read_bytes() if pyproject.exists() else b"")
            + repr(extras).encode()
            + sys.version.encode()
        ).hexdigest()[:16]
        if pyproject.exists() and not requirements.exists():
            # pip installs this project's code too; an unchanged manifest does
            # not mean its installed modules are unchanged between releases.
            digest = uuid.uuid4().hex[:16]
        environment = site / "environments" / digest
        python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        marker = environment / ".ready"
        if not marker.exists():
            if environment.exists():
                shutil.rmtree(environment)
            run_build([base_python(), "-m", "venv", str(environment)], candidate, log, build_env)
            command = [str(python), "-m", "pip", "install"]
            if requirements.exists():
                verification = (
                    ["--require-hashes", "--only-binary=:all:"]
                    if service.strict_dependencies
                    else []
                )
                run_build(
                    [*command, *verification, "-r", str(requirements)], candidate, log, build_env
                )
            elif pyproject.exists():
                run_build([*command, str(candidate)], candidate, log, build_env)
            if extras:
                if service.strict_dependencies:
                    run_build(
                        [
                            str(python),
                            "-c",
                            "import importlib.util; assert all(importlib.util.find_spec(m) for m in "
                            + repr(extras)
                            + "), 'Include the server runtime in your hashed lockfile'",
                        ],
                        candidate,
                        log,
                        build_env,
                    )
                else:
                    run_build([*command, *extras], candidate, log, build_env)
            marker.touch()
        service.environment_dir = environment
    else:
        service.environment_dir = None
    if service.build_command:
        run_build(
            shell_command(service.build_command),
            candidate,
            log,
            process_environment(service, candidate, store),
        )
    elif service.type == "dynamic" and "build" in package.get("scripts", {}):
        run_build(
            [executable("npm"), "run", "build"],
            candidate,
            log,
            process_environment(service, candidate, store),
        )


def trim_dependencies(path: Path) -> None:
    for current, directories, files in os.walk(path):
        for name in list(directories):
            if name in EXCLUDED or (Path(current).name == ".next" and name == "cache"):
                target = Path(current) / name
                if target.is_symlink():
                    target.unlink()
                else:
                    shutil.rmtree(target)
                directories.remove(name)


class Release:
    """A reversible directory promotion; retain exactly one previous release."""

    def __init__(self, site: Path):
        self.site = site
        site.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.candidate = site / "candidate"
        self.live = site / "live"
        self.previous = site / "previous"
        self.obsolete = site / ".obsolete"

    def promote(self) -> None:
        if self.obsolete.exists():
            raise SpeiiError(
                f"Interrupted deployment in {self.site}; inspect .obsolete before retrying."
            )
        if self.previous.exists():
            self.previous.rename(self.obsolete)
        try:
            if self.live.exists():
                self.live.rename(self.previous)
            self.candidate.rename(self.live)
        except OSError:
            if self.previous.exists() and not self.live.exists():
                self.previous.rename(self.live)
            if self.obsolete.exists():
                self.obsolete.rename(self.previous)
            raise

    def revert(self) -> None:
        if self.live.exists():
            shutil.rmtree(self.live)
        if self.previous.exists():
            self.previous.rename(self.live)
        if self.obsolete.exists():
            self.obsolete.rename(self.previous)

    def keep_older(self) -> None:
        """Forget the release that was just replaced, and keep the one before it.

        Every step can be interrupted: recovery finishes a committed promotion.
        """
        if self.previous.exists():
            self.previous.rename(self.candidate)
        if self.obsolete.exists():
            self.obsolete.rename(self.previous)
        if self.candidate.exists():
            shutil.rmtree(self.candidate)

    def finish(self) -> None:
        if self.obsolete.exists():
            shutil.rmtree(self.obsolete)
        # Keep the previous release runnable without downloads or build hooks.
