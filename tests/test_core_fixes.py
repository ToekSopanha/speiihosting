"""Regressions found while reviewing 0.3.8 with real processes and a real Nginx."""

import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import psutil
import pytest

from speiihosting import storage
from speiihosting.config import Resources, Service, SpeiiError
from speiihosting.manager import Manager
from speiihosting.nginx import Nginx
from speiihosting.process import Worker
from speiihosting.projects import Release, copy_source, static_directory
from speiihosting.storage import write_json


def vite_project(path, build="mkdir dist && echo BUILT > dist/index.html"):
    (path / "src").mkdir(parents=True)
    (path / "index.html").write_text("<script src=/src/main.js></script>")
    (path / "src/main.js").write_text("// source")
    (path / "service-account.json").write_text('{"private_key":"secret"}')
    (path / "package.json").write_text(json.dumps({"name": "site", "scripts": {"build": build}}))
    return path


def test_unbuilt_project_source_is_never_offered_for_publishing(tmp_path):
    source = vite_project(tmp_path / "site")
    with pytest.raises(SpeiiError, match="must be built"):
        static_directory(source)
    (source / "dist").mkdir()
    (source / "dist/index.html").write_text("built")
    # The source index.html no longer makes the choice ambiguous either.
    assert static_directory(source) == source / "dist"


def test_public_copy_drops_private_files_and_keeps_well_known(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    (source / ".well-known").mkdir(parents=True)
    (source / ".well-known/security.txt").write_text("contact")
    for name in ("index.html", "app.js", "data.json", "robots.txt"):
        (source / name).write_text("public")
    for name in (
        ".env",
        ".env.production",
        "server.KEY",
        "users.sqlite3",
        "my-service-account.json",
        "package.json",
        "Dockerfile",
        "backup.sql",
    ):
        (source / name).write_text("private")
    copy_source(source, target, public=True)
    assert sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()) == [
        ".well-known/security.txt",
        "app.js",
        "data.json",
        "index.html",
        "robots.txt",
    ]


@pytest.mark.parametrize("chosen,command", [("dist", True), (None, True), (None, False)])
def test_first_release_is_built_instead_of_serving_a_stale_folder(
    store, tmp_path, monkeypatch, chosen, command
):
    source = vite_project(tmp_path / "site")
    (source / "dist").mkdir()
    (source / "dist/index.html").write_text("STALE")
    seen = []

    def build(arguments, cwd, log, env=None):
        seen.append(arguments)
        (cwd / "dist").mkdir(exist_ok=True)
        (cwd / "dist/index.html").write_text("BUILT")

    monkeypatch.setattr("speiihosting.manager.prepare", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.manager.run_build", build)
    monkeypatch.setattr("speiihosting.manager.executable", lambda name: name)
    monkeypatch.setattr("speiihosting.manager.ensure_daemon", lambda _: None)
    monkeypatch.setattr("speiihosting.manager.wait_service", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.nginx.Nginx.apply", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.doctor.find_binary", lambda *a: "found")
    service = Manager(store).host(
        "frontend",
        source,
        directory=chosen and source / chosen,
        build="custom build" if command else None,
        share="local",
    )
    assert len(seen) == 1
    assert (store.site("site") / "live/index.html").read_text() == "BUILT"
    assert service.static_dir == str(source / "dist")
    # The user's own folder is left alone.
    assert (source / "dist/index.html").read_text() == "STALE"


def test_a_failing_bot_keeps_retrying_slowly_and_recovers(store, tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(
        "speiihosting.process.time",
        SimpleNamespace(monotonic=lambda: clock[0], sleep=time.sleep, time=time.time),
    )
    marker = tmp_path / "internet"
    code = f"import pathlib, time, sys\nif not pathlib.Path({str(marker)!r}).exists(): sys.exit(1)\ntime.sleep(60)"
    worker = Worker(store, "bot", [sys.executable, "-c", code], tmp_path, 1)
    delays = []
    try:
        for _ in range(9):
            worker.tick()
            worker.process.wait(timeout=10)
            worker.tick()
            delays.append(worker.retry_at - clock[0])
            clock[0] = worker.retry_at + 0.1
        assert delays == [1, 2, 4, 8, 10, 30, 60, 120, 240]
        assert worker.status()["status"] == "crashed"
        marker.touch()
        worker.tick()
        assert worker.status()["status"] == "running"
        clock[0] += 61
        worker.tick()
        assert not worker.crashed and worker.streak == 0
    finally:
        worker.stop()


def test_memory_is_unlimited_unless_the_user_sets_a_limit(store, tmp_path):
    assert Resources().memory_mb is None
    service = Service(name="app", type="bot", source=tmp_path)
    saved = service.model_dump(mode="json")
    # A record written by 0.3.8, which stored its default as a user choice.
    old = {k: v for k, v in saved.items() if k not in {"local_port", "quick_tunnel"}}
    old["resources"] = {"memory_mb": 512, "cpus": 1, "pids": 128}
    custom = {**old, "name": "limited", "resources": {"memory_mb": 300, "cpus": 1, "pids": 128}}
    write_json(store.home / "services.json", {"app": old, "limited": custom})
    assert store.services()["app"].resources.memory_mb is None
    assert store.services()["limited"].resources.memory_mb == 300


def test_routing_reaches_the_api_and_reports_the_visitor(
    store, tmp_path, local_nginx, free_port, http_app
):
    live = store.site("web") / "live"
    (live / ".well-known").mkdir(parents=True)
    (live / "index.html").write_text("SPA")
    (live / ".well-known/security.txt").write_text("contact")
    (tmp_path / "main.py").write_text(
        "import sys\nfrom http.server import *\n"
        "class H(BaseHTTPRequestHandler):\n"
        " def do_GET(self):\n"
        "  self.rfile.read(int(self.headers.get('Content-Length', 0)))\n"
        "  b = f\"{self.path} {self.headers['X-Real-IP']} {self.headers['Host']}\".encode()\n"
        "  self.send_response(200); self.send_header('Content-Length', str(len(b)))\n"
        "  self.end_headers(); self.wfile.write(b)\n"
        " do_POST = do_GET\n"
        " def log_message(self, *a): pass\n"
        f"ThreadingHTTPServer(('127.0.0.1', {free_port}), H).serve_forever()\n"
    )
    services = {
        "web": Service(
            name="web",
            type="frontend",
            source=tmp_path,
            full_domain="web.example.com",
            backend="api",
        ),
        "api": Service(name="api", type="backend", source=tmp_path, port=free_port),
    }
    nginx = Nginx(store)
    nginx.apply(services)
    api = subprocess.Popen([sys.executable, str(tmp_path / "main.py")])
    server = subprocess.Popen(nginx.command("-g", "daemon off;"))
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{local_nginx}",
            headers={"Host": "web.example.com", "CF-Connecting-IP": "203.0.113.7"},
            trust_env=False,
            transport=httpx.HTTPTransport(retries=5),
        ) as client:
            for _ in range(50):
                if client.get("/api/ready").status_code == 200:
                    break
                time.sleep(0.1)
            upload = "/api/uploads/avatar-1700000000.png"
            assert client.get(upload).text == (
                "/uploads/avatar-1700000000.png 203.0.113.7 web.example.com"
            )
            assert client.get("/.well-known/security.txt").text == "contact"
            assert client.get("/.well-known/missing").status_code == 404
            assert client.get("/.env").status_code == 403
            assert client.get("/api").headers["location"] == "/api/"
            assert client.post("/api/upload", content=b"x" * 11_000_000).status_code == 200
        assert "203.0.113.7" in (store.home / "logs/web.access.log").read_text()
    finally:
        server.terminate()
        api.terminate()
        server.wait(timeout=10)
        api.wait(timeout=10)


def test_other_services_can_change_while_one_builds(store, tmp_path, monkeypatch):
    for name in ("steady", "slow"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "bot.py").write_text("import time\nwhile True: time.sleep(1)\n")
    manager = Manager(store)
    manager.host("bot", tmp_path / "steady", install=False)
    building, finish = threading.Event(), threading.Event()
    original = Manager.stage

    def slow_stage(self, service, *args, **kwargs):
        if service.name == "slow":
            building.set()
            assert finish.wait(20)
        return original(self, service, *args, **kwargs)

    monkeypatch.setattr(Manager, "stage", slow_stage)
    outcome = []
    thread = threading.Thread(
        target=lambda: outcome.append(Manager(store).host("bot", tmp_path / "slow", install=False))
    )
    thread.start()
    try:
        assert building.wait(10)
        started = time.monotonic()
        assert manager.lifecycle("steady", "stop").status == "stopped"
        assert time.monotonic() - started < 10
        with pytest.raises(SpeiiError, match="being built"):
            manager.host("bot", tmp_path / "slow", install=False)
    finally:
        finish.set()
        thread.join(timeout=30)
    assert outcome and store.resolve("slow").status == "running"
    # A change made during the build is not undone by it.
    assert store.resolve("steady").status == "stopped"


def test_failed_first_build_leaves_nothing_behind(store, tmp_path):
    source = tmp_path / "broken"
    source.mkdir()
    (source / "bot.py").write_text("print('never runs')")
    with pytest.raises(SpeiiError, match="command failed"):
        Manager(store).host(
            "bot", source, install=False, build=f'"{sys.executable}" -c "raise SystemExit(1)"'
        )
    assert store.services() == {}
    assert not store.site("broken").exists()
    assert store.reservations() == []


def test_builds_reserve_their_ports(store, tmp_path, free_port):
    manager = Manager(store)
    pending = Service(name="pending", type="backend", source=tmp_path, port=free_port)
    with store.reserve(pending):
        assert free_port in manager.taken_ports({})
        assert free_port not in manager.taken_ports({}, exclude="pending")
    assert free_port not in manager.taken_ports({})


def test_release_directories_survive_interrupted_new_service(store, tmp_path):
    release = Release(store.site("kept"))
    (release.site / "data").mkdir()
    (release.site / "data/user.db").write_text("keep")
    release.candidate.mkdir()
    Manager(store).discard(release)
    assert [p.name for p in release.site.iterdir()] == ["data"]


def test_saving_waits_while_windows_keeps_the_file_busy(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    storage.write_json(path, {"n": 1})
    real, refusals = os.replace, [PermissionError(13, "busy"), PermissionError(13, "busy")]

    def replace(source, target):
        if refusals:
            raise refusals.pop()
        real(source, target)

    monkeypatch.setattr(storage.os, "replace", replace)
    monkeypatch.setattr(storage, "SHARES_FILES", False)
    storage.write_json(path, {"n": 2})
    assert storage.read_json(path) == {"n": 2} and not refusals
    # Elsewhere, and after a while on Windows, a refusal is a real problem.
    refusals.append(PermissionError(13, "not allowed"))
    monkeypatch.setattr(storage, "SHARES_FILES", True)
    with pytest.raises(PermissionError):
        storage.write_json(path, {"n": 3})
    assert [item.name for item in tmp_path.iterdir()] == ["state.json"]


def test_a_helper_that_ends_does_not_make_its_project_look_broken(store, tmp_path, monkeypatch):
    helper = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    gone = psutil.Process(helper.pid)
    helper.communicate(b"\n")
    children = psutil.Process.children
    # Keep the real ones: on Windows the program itself is a child of a launcher.
    monkeypatch.setattr(
        psutil.Process,
        "children",
        lambda self, recursive=False: [gone, *children(self, recursive=recursive)],
    )
    service = Service(name="busy", type="bot", source=tmp_path, resources=Resources(memory_mb=32))
    command = [sys.executable, "-c", "import time; x = b'x' * 2**26; time.sleep(60)"]
    worker = Worker(store, "busy", command, tmp_path, 1, service=service)
    try:
        worker.tick()
        status = worker.status()
        assert status["status"] == "running" and status["memory"] > 0
        # The memory limit still works while helpers come and go.
        deadline = time.monotonic() + 10
        while not worker.terminating and time.monotonic() < deadline:
            worker.limit_check_at = 0
            worker.tick()
            time.sleep(0.05)
        assert worker.terminating
    finally:
        worker.stop()
