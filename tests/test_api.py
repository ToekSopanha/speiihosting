"""The local API behind the graphical app, exercised over real HTTP."""

import json
import re
import subprocess
import sys
import threading
import time

import httpx
import pytest

from speiihosting import api
from speiihosting.api import readable
from speiihosting.config import SpeiiError
from speiihosting.detection import explain
from speiihosting.manager import Manager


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
