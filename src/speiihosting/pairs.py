"""A project folder that holds a website and its API, such as frontend/ and backend/.

Both parts stay ordinary services. The API's `part_of` names its website, and the
website's `backend` names the API, so they are shown, updated and removed as one.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .config import Service, SpeiiError
from .packages import read_text
from .projects import EXCLUDED, OUTPUTS, manifest, project_name
from .security import app_values

WEBSITE_NAMES = {"frontend", "front", "client", "web", "website", "webapp", "ui", "www"}
API_NAMES = {"backend", "back", "server", "api", "service"}
# Monorepos keep their parts one level deeper.
GROUPS = ("apps", "packages")
# These render pages themselves, so they are the website even though they are a server.
PAGE_SERVERS = {"next", "nuxt", "@remix-run/node", "@sveltejs/kit", "astro"}
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".php", ".vue", ".svelte", ".json"}
# A route such as "/api/users", or Django's "api/".
API_ROUTE = re.compile(r"""["'`]/?api(?:/|["'`])""")
# The port an API listens on when nobody tells it another one.
CODE_PORT = re.compile(
    r"\.listen\(\s*(\d{4,5})|\bPORT\b\s*(?:\|\||\?\?|,)\s*[\"']?(\d{4,5})"
    r"|\b(?:const|let|var)\s+port\s*=\s*(\d{4,5})|\.run\([^)]*\bport\s*=\s*(\d{4,5})",
    re.IGNORECASE,
)
# While developing, websites call their API at such an address. The ports after it
# are where the website itself runs then (Angular and Vite).
DEV_API = re.compile(
    r"\b(?:https?|wss?)://(?:localhost|127\.0\.0\.1|0\.0\.0\.0):(?!(?:4200|4173|517\d)\b)(\d{2,5})\b"
)


def words(folder: Path) -> set[str]:
    return set(re.split(r"[^a-z]+", folder.name.lower()))


def role(folder: Path) -> str | None:
    from .detection import suggest_type

    try:
        kind = suggest_type(folder)
        if kind == "frontend":
            return "website"
        if kind == "dynamic":
            dependencies = manifest(folder).get("dependencies", {})
            return "website" if PAGE_SERVERS & set(dependencies) else "api"
    except (SpeiiError, OSError):
        pass
    return None


def folders(source: Path) -> list[Path]:
    found = []
    for parent in (source, *(source / name for name in GROUPS)):
        if parent.is_dir():
            found += [
                path
                for path in sorted(parent.iterdir())
                if path.is_dir()
                and not path.is_symlink()
                and not path.name.startswith(".")
                and path.name not in EXCLUDED
            ]
    return found


def find(source: Path) -> tuple[Path, Path] | None:
    """The website and the API in this folder, when there is exactly one of each."""
    roles = {path: role(path) for path in folders(source)}

    def choose(wanted: str, names: set[str], need_name: bool) -> Path | None:
        fitting = [path for path, found in roles.items() if found == wanted]
        named = [path for path in fitting if words(path) & names]
        if len(named) == 1:
            return named[0]
        return fitting[0] if len(fitting) == 1 and not need_name else None

    own = role(source)
    website = choose("website", WEBSITE_NAMES, need_name=own is not None)
    api = choose("api", API_NAMES, need_name=own is not None)
    # One part can be the main folder itself, with the other one inside it.
    if website is None and own == "website":
        website = source
    elif api is None and own == "api":
        api = source
    return (website, api) if website and api else None


def code(folder: Path, without: Path | None = None):
    """The text of a project's own code, without what it installed or built."""
    count = 0
    for current, directories, names in os.walk(folder):
        directories[:] = [
            name
            for name in directories
            if name not in EXCLUDED | OUTPUTS
            and not name.startswith(".")
            and Path(current) / name != without
        ]
        for name in names:
            path = Path(current) / name
            if path.suffix not in CODE or name == "package-lock.json":
                continue
            try:
                if path.stat().st_size > 500_000:
                    continue
                count += 1
                if count > 1000:
                    return
                yield read_text(path)
            except OSError:
                continue


def api_port(api: Path, website: Path | None = None) -> int | None:
    """The port this API was written for. Some have it fixed in their code."""
    for text in code(api, website):
        if match := CODE_PORT.search(text):
            port = int(next(value for value in match.groups() if value))
            if 1024 <= port <= 65535:
                return port
    if website:
        for text in code(website, api):
            if match := DEV_API.search(text):
                port = int(match[1])
                if 1024 <= port <= 65535:
                    return port
    return None


def prefix(website: Path) -> str:
    """Where visitors reach the API. Next.js can have its own pages below /api."""
    own = any(
        (website / base / "api").is_dir() for base in ("app", "pages", "src/app", "src/pages")
    )
    return "/backend" if own else "/api"


def keeps_prefix(api: Path, website: Path) -> bool:
    """Whether the API's own routes already start with /api."""
    return any(API_ROUTE.search(text) for text in code(api, website))


def describe(source: Path, explain) -> dict | None:
    found = find(source)
    if not found:
        return None
    website, api = found
    path = prefix(website)
    shared = (source / ".env").is_file() and not (api / ".env").is_file()
    settings = app_values(source / ".env") if shared else None
    site_details, api_details = explain(website), explain(api, settings)
    return {
        "name": project_name(source, None) if website != source else site_details["name"],
        "website": {**site_details, "folder": label(source, website)},
        "api": {
            **api_details,
            "folder": label(source, api),
            "port": api_port(api, website) or api_details["port"],
        },
        "prefix": path,
        "keep_prefix": path == "/api" and keeps_prefix(api, website),
        "has_env": shared,
    }


def label(source: Path, part: Path) -> str:
    return "main folder" if part == source else part.relative_to(source).as_posix()


def api_name(name: str) -> str:
    return f"{name[:59]}-api"


def api_of(services: dict[str, Service], name: str) -> Service | None:
    """The API that is one project with this website."""
    website = services.get(name)
    api = services.get(website.backend) if website and website.backend else None
    return api if api and api.part_of == name else None


def connect(folder: Path, service: Service) -> set[str]:
    """Point finished pages at the API's public path instead of a localhost address.

    Visitors have no API on their own computer. Only the published copy changes.
    Returns the addresses that were replaced.
    """
    target = "" if not service.api_strip_prefix else service.api_prefix
    replaced: set[str] = set()

    def change(match: re.Match) -> str:
        replaced.add(match[0])
        return target

    if service.type == "dynamic":
        folder = folder / ".next/static"
    for path in sorted(folder.rglob("*")) if folder.is_dir() else ():
        if path.suffix not in {".js", ".mjs", ".html"} or not path.is_file():
            continue
        try:
            old = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        new = DEV_API.sub(change, old)
        if new != old:
            path.write_bytes(new.encode("utf-8"))
    return replaced
