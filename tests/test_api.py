"""The local API behind the graphical app, exercised over real HTTP."""

import json
import re
import shutil
import subprocess
import sys
import threading
import time

import httpx
import pytest

from speiihosting import api
from speiihosting.api import readable
from speiihosting.config import Service, SpeiiError
from speiihosting.detection import explain
from speiihosting.manager import Manager
from speiihosting.process import note

NOBODY = {"Authorization": "Bearer wrong"}


@pytest.fixture
def panel(store, tmp_path, monkeypatch):
    page = tmp_path / "package/webui"
    page.mkdir(parents=True)
    (page / "index.html").write_text("<title>panel</title>")
    (page / "app.js").write_text("1")
    (tmp_path / "package/secret.txt").write_text("outside")
    monkeypatch.setattr(api, "files", lambda _: tmp_path / "package")
    # Tests must never register real autostart entries or open a browser.
    monkeypatch.setattr(api.startup, "installed", lambda: False)
    monkeypatch.setattr(api.startup, "configure", lambda *a: pytest.fail("touched autostart"))
    monkeypatch.setattr(api.webbrowser, "open", lambda url: None)
    server, url, application = api.create()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, token = url.split("/#")
    with httpx.Client(
        base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=20
    ) as client:
        client.application = application
        yield client
    server.shutdown()
    server.server_close()


def finish(client, job, timeout=40):
    assert "id" in job, job
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = next(j for j in client.get("/api/state").json()["jobs"] if j["id"] == job["id"])
        if current["status"] != "running":
            return current
        time.sleep(0.1)
    raise AssertionError("Job did not finish")


def test_requests_need_the_token_and_the_loopback_host(panel):
    assert panel.get("/api/state").status_code == 200
    assert panel.get("/api/state", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert httpx.get(f"{panel.base_url}/api/state", trust_env=False).status_code == 401
    # DNS rebinding: a public name that resolves to 127.0.0.1.
    assert panel.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert panel.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert "access-control-allow-origin" not in panel.get("/api/state").headers


def test_page_is_served_without_exposing_other_files(panel):
    assert "panel" in panel.get("/").text
    assert panel.get("/app.js").headers["content-type"] == "text/javascript"
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt"):
        assert "outside" not in panel.get(path).text


def test_errors_are_plain_messages(panel):
    assert panel.get("/api/nothing").status_code == 404
    assert "does not exist" in panel.post("/api/services/ghost/stop", json={}).json()["error"]
    assert "folder" in panel.post("/api/inspect", json={"path": "/no/such"}).json()["error"]
    assert panel.post("/api/state", content=b"[1]").status_code == 400
    assert panel.post("/api/inspect", content=b"x" * 1_000_001).status_code == 413


def test_whole_life_of_a_bot(panel, store, tmp_path):
    source = tmp_path / "helper"
    source.mkdir()
    (source / "bot.py").write_text(
        "import os, time\nprint('token', os.environ.get('TOKEN'), flush=True)\n"
        "while True: time.sleep(1)\n"
    )
    seen = panel.post("/api/inspect", json={"path": str(source)}).json()
    assert (seen["type"], seen["name"], seen["runnable"]) == ("bot", "helper", True)
    job = panel.post("/api/services", json={"path": str(source), "env": "TOKEN=first"}).json()
    assert finish(panel, job)["status"] == "done"
    state = panel.get("/api/state").json()
    assert state["hosting"] and state["services"][0]["status"] == "running"
    assert "token first" in panel.get("/api/services/helper/logs").json()["text"]
    assert panel.get("/api/services/helper/env").json()["content"] == "TOKEN=first"
    job = panel.post(
        "/api/services/helper/env", json={"content": "TOKEN=second", "restart": True}
    ).json()
    result = finish(panel, job)
    assert result["status"] == "done", result
    deadline = time.monotonic() + 10
    while "token second" not in panel.get("/api/services/helper/logs").json()["text"]:
        assert time.monotonic() < deadline
        time.sleep(0.1)
    repeated = panel.post("/api/services", json={"path": str(source)})
    assert "already used" in repeated.json()["error"]
    for action in ("deploy", "rollback", "stop", "start", "remove"):
        if action == "deploy":
            # Going back needs a version that differs from the one in use.
            (source / "notes.txt").write_text("second version")
        result = finish(panel, panel.post(f"/api/services/helper/{action}", json={}).json())
        assert result["status"] == "done", (action, result)
    assert panel.get("/api/state").json()["services"] == []


def test_failed_project_reports_why_and_keeps_its_build_log(panel, tmp_path):
    source = tmp_path / "crash"
    source.mkdir()
    (source / "bot.py").write_text("raise SystemExit('missing token')")
    result = finish(panel, panel.post("/api/services", json={"path": str(source)}).json())
    assert result["status"] == "failed" and "crash" in result["error"]
    assert "missing token" in panel.get("/api/services/crash/logs").json()["text"]


def test_web_project_goes_online_and_hosting_can_be_paused(
    panel, store, tmp_path, local_nginx, fake_cloudflared
):
    source = tmp_path / "page"
    source.mkdir()
    (source / "index.html").write_text("hi")
    unsure = panel.post("/api/services", json={"path": str(source)})
    assert "who can open" in unsure.json()["error"]
    job = panel.post("/api/services", json={"path": str(source), "visibility": "quick"}).json()
    assert finish(panel, job)["status"] == "done"
    assert panel.post("/api/hosting", json={"running": False}).json() == {}
    assert not panel.get("/api/state").json()["hosting"]
    # Reopening the app respects the pause.
    panel.application.resume()
    assert not panel.get("/api/state").json()["hosting"]
    panel.post("/api/hosting", json={"running": True})
    assert panel.get("/api/state").json()["hosting"]


def test_settings_reject_bad_values(panel, store):
    assert panel.post("/api/settings", json={"max_upload_mb": 250}).status_code == 200
    assert store.settings().max_upload_mb == 250
    assert panel.post("/api/settings", json={"max_upload_mb": 0}).status_code == 400
    assert "token" in panel.post("/api/domain/zones", json={}).json()["error"]


@pytest.mark.parametrize(
    "files,kind",
    [
        ({"index.html": "x"}, "frontend"),
        ({"index.html": "x", "package.json": '{"scripts":{"build":"vite build"}}'}, "frontend"),
        ({"package.json": '{"dependencies":{"next":"1"},"scripts":{"build":"x"}}'}, "dynamic"),
        ({"package.json": '{"dependencies":{"express":"1"},"scripts":{"start":"x"}}'}, "dynamic"),
        ({"package.json": '{"dependencies":{"discord.js":"1"}}'}, "bot"),
        ({"main.py": "from fastapi import FastAPI\napp = FastAPI()"}, "dynamic"),
        ({"main.py": "print(1)", "requirements.txt": "aiogram==3\n"}, "bot"),
        ({"notes.txt": "x"}, None),
    ],
)
def test_projects_are_recognized(tmp_path, files, kind):
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    result = explain(tmp_path)
    assert result["type"] == kind
    assert bool(result["message"]) == (kind is None) or result["needs"] or kind == "bot"


def test_core_process_exits_with_its_window(store, tmp_path):
    code = (
        "from pathlib import Path\nfrom speiihosting import api\n"
        f"api.files = lambda _: Path({str(tmp_path)!r})\napi.serve(parent=True)"
    )
    (tmp_path / "webui").mkdir()
    (tmp_path / "webui/index.html").write_text("panel")
    process = subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    url = json.loads(process.stdout.readline())["url"]
    assert httpx.get(url, trust_env=False).text == "panel"
    process.stdin.close()
    assert process.wait(timeout=10) == 0


def test_manager_progress_names_every_step(store, tmp_path):
    source = tmp_path / "steps"
    source.mkdir()
    (source / "bot.py").write_text("import time\nwhile True: time.sleep(1)\n")
    steps = []
    Manager(store, steps.append).host("bot", source, install=False)
    assert steps == ["prepare", "start"]
    assert set(steps) <= set(api.STEPS)


@pytest.mark.parametrize(
    "error,words",
    [
        ("shop exited during startup. Inspect speiihos logs shop.", "shop stopped right after"),
        (
            "shop did not become ready. Last process state: x. Inspect speiihos logs shop.",
            "in time",
        ),
        ("Nginx is missing. Run speiihos doctor --install.", "Nginx is missing. Reinstall"),
        ("cloudflared is missing; run doctor --install.", "cloudflared is missing. Reinstall"),
        ("Could not detect a runnable project. Supply --run 'your command'.", "Supply a start"),
        ("Cannot locate Django wsgi.py; supply --run.", "supply a start command"),
        (
            "shop already exists; use deploy or choose --name.",
            "shop already exists. Choose another",
        ),
        (
            "Port 80 is unavailable. Choose --port or use --auto-port.",
            "Port 80 is unavailable. Ano",
        ),
        (
            "Use --dir to select a build folder. Found: dist, build",
            "under More options: dist, build",
        ),
    ],
)
def test_window_messages_never_mention_console_commands(error, words):
    text = readable(SpeiiError(error))
    assert words in text
    assert not re.search(r"speiihos |--[a-z]|doctor|Inspect", text)


def test_the_first_screen_is_shown_until_the_user_continues(panel, monkeypatch):
    told = threading.Event()
    monkeypatch.setattr(api.reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    monkeypatch.setattr(api.reporting, "say_hello", lambda store: told.set())
    assert panel.get("/api/state").json()["welcome"] is True
    assert not told.is_set()
    assert panel.post("/api/welcome", json={}).status_code == 200
    assert told.wait(5)
    assert panel.get("/api/state").json()["welcome"] is False


def test_a_banned_computer_shows_why_and_can_only_ask_for_a_review(panel, store, monkeypatch):
    sent, launched = [], []
    monkeypatch.setattr(api.reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    monkeypatch.setattr(api.webbrowser, "open", launched.append)
    monkeypatch.setattr(api, "reveal", launched.append)
    still = {"computer": True, "sites": [], "banned": True, "why": "shop: a fake bank"}

    def send(url, body):
        sent.append(body)
        return {"blocked": {**still, "review": {"": "open"}}, "latest": "99.0.0"}

    monkeypatch.setattr(api.reporting.Reporter, "send", staticmethod(send))
    assert panel.get("/api/state").json()["banned"] is None
    api.blocks.save(store, still)
    assert panel.get("/api/state").json()["banned"] == {"why": "shop: a fake bank", "review": None}
    for path in ("services", "inspect", "settings", "hosting", "data-folder", "services/x/remove"):
        answer = panel.post(f"/api/{path}", json={"running": True})
        assert answer.status_code == 400 and "banned" in answer.json()["error"], path
    for target in ("data", "rules", "help", "download"):
        assert panel.post("/api/open", json={"target": target}).status_code == 200
    github = "https://github.com/ToekSopanha/speiihosting/"
    assert launched[0] == store.home and all(each.startswith(github) for each in launched[1:])
    assert panel.post("/api/review", json={"text": " "}).status_code == 400
    assert panel.post("/api/review", json={"text": "Hi", "name": "none"}).status_code == 404
    assert panel.post("/api/review", json={"text": "It was homework"}).status_code == 200
    assert sent[0]["text"] == "It was homework" and "site" not in sent[0]
    state = panel.get("/api/state").json()
    assert (state["banned"]["review"], state["update"]) == ("open", "99.0.0")


NODE_API = """
const http = require('http'); const VERSION = 'v1';
http.createServer((request, response) => response.end(VERSION + ' ' + request.url))
  .listen(process.env.PORT || 3456, '127.0.0.1');
"""


def test_each_part_of_a_project_has_its_own_searchable_logs(panel, store, tmp_path, monkeypatch):
    website = Service(name="shop", type="frontend", source=tmp_path, backend="shop-api")
    backend = Service(name="shop-api", type="backend", source=tmp_path, port=3001, part_of="shop")
    store.save_services({"shop": website, "shop-api": backend})
    monkeypatch.setattr(Manager, "routing", lambda *a, **k: None)
    note(store.home / "logs/shop-api.log", "ERROR: Database is missing")
    note(store.home / "logs/shop.build.log", "Building the page failed")

    def search(name, **query):
        answer = panel.get(f"/api/services/{name}/logs/search", params=query)
        return answer.status_code, answer.json()

    def texts(name, **query):
        return [entry["text"] for entry in search(name, **query)[1]["entries"]]

    (message,) = texts("shop-api", last="3600")
    assert "Database is missing" in message
    (message,) = texts("shop", last="3600")
    assert "Building the page failed" in message
    assert texts("shop-api", q="-database") == texts("shop-api", to="1000") == []
    assert texts("shop-api", levels="info") == []
    assert texts("shop-api", levels="error,warning") == texts("shop-api")
    assert search("shop-api", last="soon")[0] == 400
    assert search("ghost")[0] == 404
    assert panel.get("/api/services/shop/logs/search", headers=NOBODY).status_code == 401

    assert search("shop-api")[1]["browser_errors"] is None
    assert panel.post("/api/services/shop/browser-errors", json={"on": False}).json() == {}
    assert store.services()["shop"].browser_errors is False
    assert search("shop")[1]["browser_errors"] is False
    assert panel.post("/api/services/ghost/browser-errors", json={"on": True}).status_code == 404


@pytest.mark.skipif(not shutil.which("npm"), reason="requires Node.js")
def test_a_frontend_and_backend_folder_is_one_project(panel, store, tmp_path, local_nginx):
    source = tmp_path / "shop"
    (source / "frontend").mkdir(parents=True)
    (source / "frontend/index.html").write_text("page calling http://localhost:3456/users")
    (source / "backend").mkdir()
    (source / "backend/index.js").write_text(NODE_API)
    (source / ".env").write_text("SHARED=yes")
    found = panel.post("/api/inspect", json={"path": str(source)}).json()
    assert found["pair"]["api"]["port"] == 3456
    job = panel.post(
        "/api/services", json={"path": str(source), "api": {}, "visibility": "local"}
    ).json()
    assert len(job["steps"]) == 4
    busy = panel.post("/api/services/shop-api/logs", json={})
    assert busy.status_code in {400, 404}
    done = finish(panel, job)
    assert done["status"] == "done", done
    assert "http://localhost:3456" in done["warnings"][0]

    def services():
        return {s["name"]: s for s in panel.get("/api/state").json()["services"]}

    def act(action, **body):
        result = finish(panel, panel.post(f"/api/services/shop/{action}", json=body).json())
        assert result["status"] == "done", result
        return result

    def ask(path):
        return httpx.get(services()["shop"]["local_url"] + path, trust_env=False).text

    assert services()["shop-api"]["part_of"] == "shop"
    assert panel.get("/api/services/shop-api/env").json()["content"] == "SHARED=yes"
    assert ask("/") == "page calling /api/users"
    assert ask("/api/users") == "v1 /users"
    assert "had changed" in act("deploy")["warnings"][-1]
    (source / "backend/index.js").write_text(NODE_API.replace("v1", "v2"))
    assert act("deploy")["warnings"] == []
    assert ask("/api/users") == "v2 /users"
    act("rollback")
    assert ask("/api/users") == "v1 /users"
    assert services()["shop"]["previous"]["newer"] is True
    act("stop")
    assert {s["desired_status"] for s in services().values()} == {"stopped"}
    act("remove")
    assert services() == {}


def test_choosing_the_data_folder(panel, tmp_path, monkeypatch):
    monkeypatch.delenv("SPEIIHOSTING_HOME")
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path))
    (tmp_path / "disk").mkdir()
    assert panel.get("/api/state").json()["data_folder_open"] is True
    body = {"path": str(tmp_path / "disk")}
    target = str((tmp_path / "disk/SpeiiHosting").resolve())
    assert panel.post("/api/data-folder", json=body).json() == {"folder": target}
    assert not (tmp_path / "disk/SpeiiHosting").exists()
    assert panel.post("/api/data-folder", json={**body, "confirm": True}).status_code == 200
    assert panel.get("/api/state").json()["data_folder"] == target
