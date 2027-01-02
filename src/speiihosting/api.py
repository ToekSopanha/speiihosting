"""The local HTTP API and web page behind the graphical app.

It listens on 127.0.0.1 only. Every API request needs a random token that is
created at launch, and the Host header must be the loopback address, so neither
another website nor a rebound DNS name can control hosting.
"""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import re
import secrets
import shutil
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import psutil
from pydantic import ValidationError

from . import (
    __version__,
    blocks,
    cloudflare,
    location,
    pairs,
    preferences,
    reporting,
    startup,
)
from .config import SpeiiError
from .detection import explain
from .doctor import find_binary
from .inspection import describe
from .log_search import LEVELS, STAMPS, Search, sources_of
from .manager import Manager
from .nginx import collects_errors
from .process import alive, ensure_daemon, stop_daemon
from .storage import Store, atomic_write, read_json

BODY_LIMIT = 1_000_000
LOG_KINDS = {"app": "log", "build": "build.log", "tunnel": "tunnel.log", "visitors": "access.log"}
STEPS = {
    "prepare": "Copying and preparing your project",
    "start": "Starting it and checking that it answers",
    "address": "Getting your web address",
}
# A website and its API in one project.
PAIR_STEPS = {
    ("api", "prepare"): "Copying and preparing the API",
    ("api", "start"): "Starting the API and checking that it answers",
    ("website", "prepare"): "Building the website",
    ("website", "start"): "Starting the website and connecting its API",
}


class Missing(SpeiiError):
    """An unknown address in the local API."""


class Jobs:
    """Long operations run in the background; the page polls their progress."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items: dict[str, dict] = {}

    def start(self, action: str, name: str, work, steps=None, api: str | None = None) -> dict:
        job = {
            "id": uuid.uuid4().hex,
            "action": action,
            "name": name,
            "status": "running",
            "step": None,
            "steps": list(steps or (STEPS["prepare"], STEPS["start"])),
            # The second part of this project, whose log can be read meanwhile.
            "api": api,
            "started": time.time(),
            "finished": None,
            "error": None,
            "warnings": [],
        }
        with self.lock:
            busy = {
                n
                for j in self.items.values()
                if j["status"] == "running"
                for n in (j["name"], j["api"])
            }
            if {name, api} & (busy - {None}):
                raise SpeiiError(f"{name} is busy. Wait for the current step to finish.")
            self.items[job["id"]] = job
            for old in [j for j in self.items.values() if j["status"] != "running"][:-20]:
                self.items.pop(old["id"])

        def run():
            def progress(step: str) -> None:
                job["step"] = STEPS.get(step, step)

            try:
                job["warnings"] = [plain(warning) for warning in work(progress) or []]
                job["status"] = "done"
            except Exception as error:
                job["error"] = readable(error)
                job["status"] = "failed"
            job["finished"] = time.time()

        # Not a daemon thread: closing the window must not cut a deployment short.
        threading.Thread(target=run, name=f"job-{name}").start()
        return job

    def all(self) -> list[dict]:
        with self.lock:
            return [dict(job) for job in self.items.values()]


# The core writes for the console. People using the window have no commands to run.
WORDING = [
    (
        r"Supervisor did not start\..*",
        "Hosting did not start. Close SpeiiHosting, open it again and try once more.",
    ),
    (
        r"Public routing failed to start\..*",
        "The web server or the Cloudflare connection did not start. Try again in a moment.",
    ),
    (
        r"(\S+) exited during startup\..*",
        r"\1 stopped right after it started. Its messages show why.",
    ),
    (r": speiihos logs \S+\.$", "."),
    (r"(\S+) crashed\. Inspect.*", r"\1 stopped by itself. Its messages show why."),
    (r"did not become ready\..*", "did not answer in time. Its messages may show why."),
    (r"did not become stopped\..*", "did not stop in time. Try again."),
    (
        r"Build/dependency command failed\..*",
        "Installing or building the project failed. The build log shows why.",
    ),
    (r"Run speiihos init .*", "Connect your domain in Settings first."),
    (r"(is missing)[.;] [Rr]un (speiihos )?doctor --install\.", r"\1. Reinstall SpeiiHosting."),
    (
        r"no built index\.html was found\. Use --dir .*",
        "its finished pages were not found. Check the build command under More options.",
    ),
    (
        r"Use --dir to select a build folder\. Found: none.*",
        "No finished pages (index.html) were found in this folder.",
    ),
    (
        r"Use --dir to select a build folder\. Found: (.*)",
        r"More than one folder has finished pages. Name one under More options: \1",
    ),
    (r"(; |Supply |supply )?--run.*", r"\1a start command under More options."),
    (r"already exists; use deploy or choose --name", "already exists. Choose another name"),
    (
        r"Use one lowercase DNS label for --subdomain.*",
        "The address can only use small letters, numbers and -.",
    ),
    (r"--backend must identify a backend service", "Choose a private API to connect"),
    (r" Choose --port or use --auto-port\.", " Another program is using it."),
    (
        r"cache purge failed\. Retry speiihos purge\.",
        "Cloudflare may still show the old version for a while.",
    ),
    (r"Deployment succeeded; ", "The update worked. "),
    (
        r"There is no previous release to roll back to\.",
        "There is no older version. It appears here after you change your project and update it.",
    ),
    (r"Run speiihos deploy --reset-data to use it\.", "To use it, choose Reset saved data."),
]


def plain(text: str) -> str:
    for pattern, words in WORDING:
        text = re.sub(pattern, words, text, flags=re.DOTALL)
    return text


def readable(error: Exception) -> str:
    if isinstance(error, SpeiiError):
        return plain(str(error))
    if isinstance(error, (ValidationError, ValueError)):
        text = str(error)
        # Validation messages can repeat their input, which may be a secret.
        return (
            "Some of the values are not valid. Check the name and the options."
            if (isinstance(error, ValidationError) or len(text) > 200)
            else text
        )
    if isinstance(error, OSError):
        return f"The computer refused a file or network operation: {error.strerror or error}"
    traceback.print_exception(error)
    return "Something went wrong inside SpeiiHosting. The details are in the core log."


class App:
    def __init__(self):
        self.jobs = Jobs()
        self.search = Search()
        self.autostart: tuple[float, bool] = (0.0, False)
        Store()  # Says at once when the data folder cannot be used.

    @property
    def paused(self) -> Path:
        return Store().home / "paused"

    # ---- reading ----------------------------------------------------------
    def state(self) -> dict:
        store = Store()
        settings = store.settings()
        runtime = read_json(store.home / "runtime.json", {})
        running = alive(store, "speii-daemon")
        if time.monotonic() - self.autostart[0] > 30:
            self.autostart = (time.monotonic(), startup.installed())
        return {
            "version": __version__,
            "welcome": reporting.must_ask(store),
            # The first screen is shown again when a new version sends more than before.
            "returning": bool(read_json(store.home / "welcome.json", {}).get("accepted")),
            "banned": blocks.banned(store),
            "update": reporting.update(store),
            "hosting": running,
            "problem": (plain(runtime.get("infrastructure_error") or "") or None)
            if running
            else None,
            "services": [describe(store, s, disk=False) for s in store.services().values()],
            "jobs": self.jobs.all(),
            "settings": {
                "autostart": self.autostart[1],
                "sleep_prevent": settings.sleep_prevent,
                "max_upload_mb": settings.max_upload_mb,
                "domain": settings.default_domain if settings.tunnel_id else None,
                "reporting": reporting.host(store),
            },
            "tools": {
                "nginx": bool(find_binary("nginx", store)),
                "cloudflared": bool(find_binary("cloudflared", store)),
                "node": bool(shutil.which("node") and shutil.which("npm")),
            },
            "data_folder": str(store.home),
            "data_folder_open": location.can_change(store),
            "data_folder_problem": location.problem(store.home),
        }

    def logs(self, name: str, kind: str) -> dict:
        store = Store()
        if kind not in LOG_KINDS:
            raise Missing("Unknown log.")
        path = store.home / "logs" / f"{self.known(store, name)}.{LOG_KINDS[kind]}"
        try:
            with path.open("rb") as handle:
                size = handle.seek(0, 2)
                handle.seek(max(0, size - 100_000))
                text = handle.read().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return {"text": ""}
        # Drop a partial first line and terminal color codes.
        text = STAMPS.sub("", text if size <= 100_000 else text.partition("\n")[2])
        return {"text": re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)}

    def search_logs(self, name: str, query: dict) -> dict:
        """The logs of one part of a project, filtered the way the Logs page asks."""
        store = Store()
        services = store.services()
        sources = sources_of(self.known(store, name), services)
        levels = tuple(level for level in LEVELS if level in query.get("levels", ",".join(LEVELS)))

        def number(key: str) -> float | None:
            return float(query[key]) if query.get(key) else None

        found = self.search.run(
            store.home / "logs",
            sources,
            source=query.get("source", ""),
            last=number("last"),
            start=number("from"),
            end=number("to"),
            query=query.get("q", "")[:500],
            levels=levels,
            limit=max(0, min(int(query.get("limit", 300)), 5000)),
        )
        service = services.get(name)
        # None where it does not apply, such as an API.
        found["browser_errors"] = (
            service.browser_errors and collects_errors(store)
            if service and service.type == "frontend"
            else None
        )
        return found

    def browser_errors(self, name: str, body: dict) -> dict:
        store = Store()
        if name not in store.services():
            raise Missing(f"{name} does not exist any more.")
        Manager(store).set_browser_errors(name, body.get("on") is True)
        return {}

    def known(self, store: Store, name: str) -> str:
        """A registered name, or one that is being built by a running job."""
        if name in store.services() or any(name in {j["name"], j["api"]} for j in self.jobs.all()):
            store.env_file(name)  # Validates the name before it becomes a path.
            return name
        raise Missing(f"{name} does not exist any more.")

    def env(self, name: str) -> dict:
        store = Store()
        path = store.env_file(self.known(store, name))
        return {"content": path.read_text(encoding="utf-8-sig") if path.is_file() else ""}

    # ---- changing ---------------------------------------------------------
    def register_autostart(self, store: Store) -> list[str]:
        self.paused.unlink(missing_ok=True)
        try:
            if store.settings().autostart and not startup.installed():
                startup.configure(store, True)
            self.autostart = (0.0, False)
            return []
        except (SpeiiError, OSError) as error:
            return [f"It is online, but it will not start with the computer: {readable(error)}"]

    def host(self, body: dict) -> dict:
        store = Store()
        source = Path(str(body.get("path", "")))
        details = explain(source)
        if isinstance(body.get("api"), dict):
            return self.host_pair(store, body, details)
        kind = body.get("type") or details["type"]
        if kind not in {"frontend", "dynamic", "backend", "bot"}:
            raise SpeiiError("Choose what kind of project this is.")
        name = self.free_name(store, body.get("name") or details["name"])
        values: dict = {**self.commands(body), "name": name, "reuse_data": True}
        if kind in {"dynamic", "backend"}:
            values |= {"port": int(body.get("port") or details["port"]), "auto_port": True}
        if kind in {"frontend", "dynamic"}:
            values |= self.audience(body, name)
        if body.get("env"):
            atomic_write(store.env_file(name), str(body["env"]))

        def work(progress):
            manager = Manager(store, progress)
            manager.host(kind, source, **values)
            return [*manager.notes, *self.register_autostart(store)]

        return self.jobs.start("host", name, work)

    def free_name(self, store: Store, name: object) -> str:
        store.env_file(str(name))  # Validates it.
        if name in store.services():
            raise SpeiiError(f"The name {name} is already used. Choose another name.")
        return str(name)

    def commands(self, body: dict) -> dict:
        return {
            "run": body.get("run") or None,
            "build": body.get("build") or None,
            "directory": Path(body["directory"]) if body.get("directory") else None,
        }

    def audience(self, body: dict, name: str) -> dict:
        visibility = body.get("visibility")
        if visibility not in {"quick", "local", "domain"}:
            raise SpeiiError("Choose who can open this site.")
        if visibility == "domain":
            return {"subdomain": str(body.get("subdomain") or name.lower())}
        return {"share": visibility}

    def host_pair(self, store: Store, body: dict, details: dict) -> dict:
        """Host the website and the API that were found in one folder."""
        pair = details["pair"]
        if not pair:
            raise SpeiiError("This folder no longer holds a website and an API. Choose it again.")
        name = self.free_name(store, body.get("name") or pair["name"])
        back = self.free_name(store, pairs.api_name(name))
        keep = bool(body.get("keep_prefix", pair["keep_prefix"]))
        website = {
            **self.commands(body),
            **self.audience(body, name),
            "name": name,
            "kind": pair["website"]["type"],
            "source": Path(pair["website"]["path"]),
            "prefix": str(body.get("prefix") or pair["prefix"]),
            "strip_prefix": not keep,
        }
        if website["kind"] == "dynamic":
            website |= {"port": pair["website"]["port"], "auto_port": True}
        api = {
            "source": Path(pair["api"]["path"]),
            "run": body["api"].get("run") or None,
            "port": int(pair["api"]["port"]),
        }
        secrets = str(body.get("env") or "")
        shared = Path(details["path"]) / ".env"
        if not secrets and pair["has_env"]:
            secrets = shared.read_text(encoding="utf-8-sig")
        if secrets:
            atomic_write(store.env_file(back), secrets)

        def work(progress):
            manager = Manager(store)
            manager.host_pair(
                website, api, lambda part, step: progress(PAIR_STEPS.get((part, step), step))
            )
            return [*manager.notes, *self.register_autostart(store)]

        return self.jobs.start("host", name, work, steps=PAIR_STEPS.values(), api=back)

    def act(self, name: str, action: str, body: dict) -> dict:
        store = Store()
        if name not in store.services():
            raise Missing(f"{name} does not exist any more.")
        api = pairs.api_of(store.services(), name)

        def work(progress):
            manager = Manager(store, progress)
            # A website and its API change together.
            lifecycle = manager.lifecycle_pair if api else manager.lifecycle
            deploy = manager.deploy_pair if api else manager.deploy
            remove = manager.remove_pair if api else manager.remove
            if action in {"start", "stop", "restart"}:
                lifecycle(name, action)
                return [] if action == "stop" else self.register_autostart(store)
            if action == "deploy":
                before = store.services()[name].released_at
                service = deploy(name, reset_data=bool(body.get("reset_data")))
                if before and service.released_at == before:
                    manager.notes.append(
                        "Nothing in your project folder had changed since the last update."
                    )
                return [*manager.notes, *cloudflare.refresh_cache(store, service)]
            if action == "rollback":
                service = deploy(name, rollback=True)
                return cloudflare.refresh_cache(store, service)
            elif action == "remove":
                remove(name, purge_data=bool(body.get("delete_data")))
            elif action == "visibility":
                manager.set_visibility(name, str(body.get("mode")), body.get("subdomain") or None)
            elif action == "link":
                manager.link(
                    name,
                    str(body.get("backend")),
                    str(body.get("prefix") or "/api"),
                    strip_prefix=bool(body.get("strip_prefix", True)),
                )
            elif action == "unlink":
                manager.unlink(name)
            return []

        if action not in {
            "start",
            "stop",
            "restart",
            "deploy",
            "rollback",
            "remove",
            "visibility",
            "link",
            "unlink",
        }:
            raise Missing("Unknown action.")
        return self.jobs.start(action, name, work, api=api.name if api else None)

    def save_env(self, name: str, body: dict) -> dict:
        store = Store()
        if name not in store.services():
            raise Missing(f"{name} does not exist any more.")
        atomic_write(store.env_file(name), str(body.get("content", "")))
        return self.act(name, "restart", {}) if body.get("restart") else {}

    def settings(self, body: dict) -> dict:
        store = Store()
        for key in ("autostart", "sleep_prevent"):
            if key in body:
                preferences.change(store, key, "on" if body[key] else "off")
        if "max_upload_mb" in body:
            preferences.change(store, "max_upload_mb", str(int(body["max_upload_mb"])))
        self.autostart = (0.0, False)
        return {}

    def data_folder(self, body: dict) -> dict:
        """Without "confirm", only tell which folder would be used."""
        folder = Path(str(body.get("path", "")))
        if not body.get("confirm"):
            return {"folder": str(location.target(folder))}
        if any(job["status"] == "running" for job in self.jobs.all()):
            raise SpeiiError("Wait until the current step is finished.")
        moved = location.move(Store(), folder)
        self.autostart = (0.0, False)
        return {"folder": str(moved.home)}

    def zones(self, body: dict) -> dict:
        client = self.client(body)
        try:
            return {"domains": [zone["name"] for zone in client.zones()]}
        finally:
            client.close()

    def client(self, body: dict) -> cloudflare.Cloudflare:
        token = str(body.get("token", "")).strip()
        if not token:
            raise SpeiiError("Paste your Cloudflare API token first.")
        settings = Store().settings()
        settings.cloudflare_api_token = token
        return cloudflare.Cloudflare(settings)

    def connect_domain(self, body: dict) -> dict:
        store = Store()
        client = self.client(body)
        try:
            with store.lock():
                zone = cloudflare.choose_zone(client.zones(), str(body.get("domain", "")))
                cloudflare.connect(store, client.settings, client, zone)
        finally:
            client.close()
        return {"domain": zone["name"]}

    def hosting(self, body: dict) -> dict:
        store = Store()
        if body.get("running"):
            self.paused.unlink(missing_ok=True)
            ensure_daemon(store)
        else:
            self.paused.touch()
            stop_daemon(store)
        return {}

    def open(self, body: dict) -> dict:
        """Open only addresses and folders this app already knows."""
        if body.get("target") == "node":
            webbrowser.open("https://nodejs.org/en/download")
            return {}
        if body.get("target") == "token":
            webbrowser.open("https://dash.cloudflare.com/profile/api-tokens")
            return {}
        if body.get("target") == "rules":
            webbrowser.open(blocks.RULES)
            return {}
        if body.get("target") == "limits":
            webbrowser.open("https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/")
            return {}
        if body.get("target") == "told":
            webbrowser.open(blocks.TOLD)
            return {}
        if body.get("target") == "help":
            webbrowser.open(blocks.HELP)
            return {}
        if body.get("target") == "download":
            webbrowser.open(blocks.DOWNLOAD)
            return {}
        store = Store()
        if body.get("target") == "data":
            reveal(store.home)
            return {}
        service = describe(store, store.resolve(str(body.get("name"))), disk=False)
        if body.get("target") == "folder":
            reveal(Path(service["source"]))
        else:
            url = service["local_url"] if body.get("target") == "local" else service["url"]
            if not url:
                raise SpeiiError("The address is not ready yet.")
            webbrowser.open(url)
        return {}

    def welcome(self) -> dict:
        """The user read on the first screen what this copy reports, and continued."""
        store = Store()
        reporting.accept(store)
        # It waits between its tries, and must not keep a closed window alive.
        threading.Thread(target=reporting.say_hello, args=(store,), daemon=True).start()
        return {}

    def review(self, body: dict) -> dict:
        """The user says why a block or a ban is a mistake."""
        store = Store()
        name = body.get("name")
        if name is not None and name not in store.services():
            raise Missing(f"{name} does not exist any more.")
        reporting.ask_review(store, name, str(body.get("text", "")))
        return {}

    def keep_asking(self) -> None:
        """Hear about a ban, or that it ended, while the window is open.

        The supervisor asks too, but it does not run when nothing is hosted.
        """
        first = True
        while True:
            try:
                store = Store()
                if reporting.accepted(store) and (first or not alive(store, "speii-daemon")):
                    reporting.ask_now(store)
            except (SpeiiError, OSError):
                pass  # Such as a data folder on a drive that is away for now.
            first = False
            time.sleep(reporting.ASK_SECONDS)

    def resume(self) -> None:
        """Opening the app brings sites back, unless the user stopped hosting."""
        store = Store()
        if not self.paused.exists() and any(
            s.status == "running" for s in store.services().values()
        ):
            ensure_daemon(store)


def reveal(path: Path) -> None:
    import os
    import subprocess

    if not path.is_dir():
        raise SpeiiError(f"The project folder has moved or was deleted: {path}")
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def handler(app: App, token: str, page: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SpeiiHosting"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, status: int, body: bytes, kind: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "connect-src 'self' ipc: http://ipc.localhost; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def json(self, status: int, value: object) -> None:
            self.reply(status, json.dumps(value, default=str).encode(), "application/json")

        def handle_request(self, method: str) -> None:
            length = self.headers.get("Content-Length", "0")
            if not length.isdigit() or int(length) > BODY_LIMIT:
                self.close_connection = True
                # Closing with unread data makes Windows drop the answer as well.
                left = min(int(length), 64 * BODY_LIMIT) if length.isdigit() else 0
                while left and (piece := self.rfile.read(min(left, 65536))):
                    left -= len(piece)
                return self.json(413, {"error": "That is too large."})
            raw = self.rfile.read(int(length))
            port = self.server.server_address[1]
            if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
                return self.json(403, {"error": "Forbidden"})
            url = urlsplit(self.path)
            if not url.path.startswith("/api/"):
                return self.static(url.path) if method == "GET" else self.json(405, {})
            sent = self.headers.get("Authorization", "")
            if not hmac.compare_digest(sent.encode(), f"Bearer {token}".encode()):
                return self.json(401, {"error": "Close this window and open SpeiiHosting again."})
            try:
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError("expected an object")
                query = {key: value[0] for key, value in parse_qs(url.query).items()}
                parts = [unquote(part) for part in url.path.split("/")[2:]]
                self.json(200, route(app, method, parts, body, query))
            except Missing as error:
                self.json(404, {"error": str(error)})
            except (SpeiiError, ValueError, OSError, httpx.HTTPError, psutil.Error) as error:
                self.json(400, {"error": readable(error)})
            except Exception as error:
                self.json(500, {"error": readable(error)})

        def static(self, path: str) -> None:
            target = (page / unquote(path).lstrip("/")).resolve()
            if not target.is_relative_to(page) or not target.is_file():
                target = page / "index.html"
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            # Windows can map .js to text/plain in its registry, which blocks modules.
            kind = {".js": "text/javascript", ".css": "text/css"}.get(target.suffix, kind)
            self.reply(200, target.read_bytes(), kind)

        def do_GET(self):
            self.handle_request("GET")

        def do_POST(self):
            self.handle_request("POST")

    return Handler


# All that the window can do on a banned computer.
WHILE_BANNED = {"welcome", "open", "review"}


def route(app: App, method: str, parts: list[str], body: dict, query: dict) -> object:
    if method == "POST" and parts[0] not in WHILE_BANNED:
        blocks.require_not_banned(Store())
    match (method, *parts):
        case ("GET", "state"):
            return app.state()
        case ("GET", "services", name, "logs"):
            return app.logs(name, query.get("kind", "app"))
        case ("GET", "services", name, "logs", "search"):
            return app.search_logs(name, query)
        case ("GET", "services", name, "env"):
            return app.env(name)
        case ("POST", "inspect"):
            return explain(Path(str(body.get("path", ""))))
        case ("POST", "services"):
            return app.host(body)
        case ("POST", "services", name, "env"):
            return app.save_env(name, body)
        case ("POST", "services", name, "browser-errors"):
            return app.browser_errors(name, body)
        case ("POST", "services", name, action):
            return app.act(name, action, body)
        case ("POST", "welcome"):
            return app.welcome()
        case ("POST", "review"):
            return app.review(body)
        case ("POST", "settings"):
            return app.settings(body)
        case ("POST", "data-folder"):
            return app.data_folder(body)
        case ("POST", "domain", "zones"):
            return app.zones(body)
        case ("POST", "domain", "connect"):
            return app.connect_domain(body)
        case ("POST", "hosting"):
            return app.hosting(body)
        case ("POST", "open"):
            return app.open(body)
    raise Missing("Unknown address.")


def create(port: int = 0) -> tuple[ThreadingHTTPServer, str, App]:
    page = Path(str(files("speiihosting").joinpath("webui"))).resolve()
    if not (page / "index.html").is_file():
        raise SpeiiError(
            "The control panel is not included in this copy. Build it with: "
            "cd desktop && npm install && npm run ui"
        )
    token = secrets.token_urlsafe(32)
    app = App()
    server = ThreadingHTTPServer(("127.0.0.1", port), handler(app, token, page))
    # The token follows '#', which browsers never send to any server or log.
    return server, f"http://127.0.0.1:{server.server_address[1]}/#{token}", app


def serve(port: int = 0, browser: bool = False, parent: bool = False) -> None:
    server, url, app = create(port)
    if parent:
        # The window reads one line, then holds stdin open while it is alive.
        print(json.dumps({"url": url}), flush=True)

        def follow_window():
            while sys.stdin.buffer.read(1024):
                pass
            server.shutdown()

        threading.Thread(target=follow_window, daemon=True).start()
    else:
        print(f"SpeiiHosting control panel: {url}\nPress Ctrl+C to close it; sites stay online.")
    if browser:
        webbrowser.open(url)
    threading.Thread(target=app.resume, daemon=True).start()
    threading.Thread(target=reporting.say_hello, args=(Store(),), daemon=True).start()
    threading.Thread(target=app.keep_asking, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="speiihosting.api")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--parent", action="store_true", help="exit when stdin closes")
    options = parser.parse_args()
    try:
        serve(options.port, parent=options.parent)
    except SpeiiError as error:
        raise SystemExit(str(error)) from None
