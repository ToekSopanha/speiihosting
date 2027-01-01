"""Going back to an older version, and a website with its API in one project folder."""

import json
import urllib.request

import pytest

from speiihosting import pairs, projects
from speiihosting.config import Service, SpeiiError
from speiihosting.detection import explain
from speiihosting.inspection import describe
from speiihosting.manager import Manager
from speiihosting.storage import write_json
from speiihosting.transactions import Phase, Transaction, recover

API = """import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer
VERSION = "v1"
class Server(HTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        open("visits.txt", "a").write("x" if self.path == "/users" else "")
        body = json.dumps([VERSION, self.path, len(open("visits.txt").read())]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *values): pass
Server(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
"""
FASTAPI = (
    "from fastapi import FastAPI\napp = FastAPI()\n@app.get('{route}')\ndef users(): return []\n"
)


def write(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def page(store, name):
    return (store.site(name) / "live/index.html").read_text()


@pytest.fixture
def quiet_hosting(monkeypatch):
    """Releases are swapped for real; nothing is started."""
    monkeypatch.setattr("speiihosting.manager.Nginx.apply", lambda *a: None)
    monkeypatch.setattr("speiihosting.manager.ensure_daemon", lambda *a: None)
    monkeypatch.setattr("speiihosting.manager.wait_service", lambda *a, **k: None)
    monkeypatch.setattr(Manager, "require", lambda *a: None)


def test_going_back_leads_to_the_version_before_and_says_which(store, tmp_path, quiet_hosting):
    site = tmp_path / "site"
    write(site / "index.html", "v1")
    Manager(store).host("frontend", site, name="site", share="local")
    assert describe(store, store.resolve("site"))["previous"] is None
    write(site / "index.html", "v2")
    Manager(store).deploy("site")
    # Pressing Update again without a change must not push v1 out.
    for _ in range(2):
        Manager(store).deploy("site")
    before = describe(store, store.resolve("site"))
    assert before["previous"]["newer"] is False
    assert before["previous"]["released_at"] < before["released_at"]
    Manager(store).deploy("site", rollback=True)
    assert page(store, "site") == "v1"
    after = describe(store, store.resolve("site"))
    # The same button now leads to the newest version, and can say so.
    assert after["previous"] == {"released_at": before["released_at"], "newer": True}
    assert after["released_at"] == before["previous"]["released_at"]
    Manager(store).deploy("site", rollback=True)
    assert page(store, "site") == "v2"
    Manager(store).deploy("site", rollback=True)
    write(site / "index.html", "v3")
    Manager(store).deploy("site")
    Manager(store).deploy("site", rollback=True)
    assert page(store, "site") == "v1"


def test_update_without_any_change_offers_no_older_version(store, tmp_path, quiet_hosting):
    write(tmp_path / "site/index.html", "v1")
    Manager(store).host("frontend", tmp_path / "site", name="site", share="local")
    Manager(store).deploy("site")
    assert describe(store, store.resolve("site"))["rollback_available"] is False
    assert sorted(path.name for path in store.site("site").iterdir()) == ["data", "live"]
    with pytest.raises(SpeiiError, match="no previous release"):
        Manager(store).deploy("site", rollback=True)
    assert page(store, "site") == "v1"


def test_versions_from_an_older_speiihosting_still_work(store, tmp_path, quiet_hosting):
    site = tmp_path / "site"
    write(site / "index.html", "v1")
    Manager(store).host("frontend", site, name="site", share="local")
    write(site / "index.html", "v2")
    Manager(store).deploy("site")
    # Version 0.4.0 wrote neither a time nor a digest.
    services = json.loads((store.home / "services.json").read_text())
    older = json.loads((store.site("site") / "previous.json").read_text())
    for record in (services["site"], older):
        for key in ("released_at", "revision", "part_of"):
            record.pop(key)
    write_json(store.home / "services.json", services)
    write_json(store.site("site") / "previous.json", older)
    assert describe(store, store.resolve("site"))["previous"] == {
        "released_at": None,
        "newer": False,
    }
    Manager(store).deploy("site", rollback=True)
    assert page(store, "site") == "v1"
    Manager(store).deploy("site")
    assert page(store, "site") == "v2"
    assert describe(store, store.resolve("site"))["previous"]["newer"] is False


@pytest.mark.parametrize("stopped_after", ["nothing", "first rename", "second rename"])
def test_keeping_the_older_version_survives_a_power_cut(store, stopped_after):
    service = Service(name="site", type="frontend", source=store.home)
    release = projects.Release(store.site("site"))
    write(release.live / "index.html", "same again")
    write(release.previous / "index.html", "same")
    write(release.obsolete / "index.html", "older")
    transaction = Transaction(store, service, {})
    transaction.begin()
    transaction.phase(Phase.COMMITTED)
    if stopped_after != "nothing":
        release.previous.rename(release.candidate)
    if stopped_after == "second rename":
        release.obsolete.rename(release.previous)
    assert recover(store) == ["site"]
    assert page(store, "site") == "same again"
    left = (release.previous / "index.html").read_text()
    assert left == ("same" if stopped_after == "nothing" else "older")
    assert sorted(path.name for path in release.site.iterdir()) == ["live", "previous"]


def test_fingerprint_follows_the_users_files_only(tmp_path):
    write(tmp_path / "package.json", '{"scripts": {"build": "x"}}')
    write(tmp_path / "src/app.js", "1")
    service = Service(name="site", type="frontend", source=tmp_path)
    secrets = tmp_path.with_suffix(".env")
    first = projects.fingerprint(service, secrets)
    write(tmp_path / "dist/index.html", "built on this computer")
    write(tmp_path / "node_modules/a/index.js", "installed")
    write(tmp_path / ".angular/cache/x", "cache")
    assert projects.fingerprint(service, secrets) == first
    write(secrets, "API_KEY=1")
    assert projects.fingerprint(service, secrets) != first
    secrets.unlink()
    write(tmp_path / "src/app.js", "2")
    assert projects.fingerprint(service, secrets) != first


@pytest.mark.parametrize(
    "files, expected",
    [
        ({"main.py": "app = FastAPI()"}, ("FastAPI", "main:app", "")),
        ({"app/main.py": "from . import db\napi: FastAPI = FastAPI()"}, ("FastAPI", "app.main:api", "")),
        ({"src/shop/app.py": "from flask import Flask\nweb = Flask(__name__)"}, ("Flask", "src.shop.app:web", "")),
        ({"app/main.py": "import database\napp = FastAPI()", "app/database.py": ""}, ("FastAPI", "main:app", "app")),
        ({"app/__init__.py": "app = Flask(__name__)"}, ("Flask", "app:app", "")),
        ({"tests/main.py": "app = FastAPI()"}, None),
        ({"backend/main.py": "app = FastAPI()", "backend/requirements.txt": ""}, None),
        ({"main.py": "print('a bot')"}, None),
    ],
)  # fmt: skip
def test_finds_python_apps_inside_a_package(tmp_path, files, expected):
    for name, text in files.items():
        write(tmp_path / name, text)
    assert projects.python_app(tmp_path) == expected


def folder(root, *, route="/api/users", call="/api/users", website="frontend", api="backend"):
    """What `ng new frontend` next to a FastAPI backend/ looks like, already built."""
    write(root / website / "index.html", f"<script>fetch('{call}')</script>")
    write(root / api / "app/main.py", FASTAPI.format(route=route))
    write(root / api / "requirements.txt", "fastapi\n")
    return root


def test_recognizes_a_website_and_an_api_in_one_folder(tmp_path):
    pair = explain(folder(tmp_path / "shop"))["pair"]
    assert pair["name"] == "shop"
    assert (pair["website"]["folder"], pair["website"]["type"]) == ("frontend", "frontend")
    assert (pair["api"]["folder"], pair["api"]["framework"]) == ("backend", "FastAPI")
    assert (pair["prefix"], pair["keep_prefix"]) == ("/api", True)
    other = explain(folder(tmp_path / "other", route="/users", website="my-client", api="srv"))
    assert other["type"] is None
    assert other["pair"]["keep_prefix"] is False


def test_one_project_is_not_taken_for_two(tmp_path):
    write(tmp_path / "site/index.html")
    write(tmp_path / "site/pages/index.html")
    assert explain(tmp_path / "site")["pair"] is None
    write(tmp_path / "flask/app.py", "app = Flask(__name__)")
    write(tmp_path / "flask/docs/index.html")
    assert explain(tmp_path / "flask")["pair"] is None
    for name in ("one", "two"):
        write(tmp_path / "many" / name / "index.html")
    write(tmp_path / "many/backend/main.py", "app = FastAPI()")
    assert explain(tmp_path / "many")["pair"] is None


def test_an_express_server_with_its_client_inside(tmp_path):
    write(
        tmp_path / "package.json",
        '{"dependencies": {"express": "4"}, "scripts": {"start": "node ."}}',
    )
    write(tmp_path / "index.js", "app.get('/users'); app.listen(process.env.PORT || 5050)")
    write(tmp_path / "client/index.html", "<script>fetch('http://localhost:5050/users')</script>")
    website, api = pairs.find(tmp_path)
    assert (website, api) == (tmp_path / "client", tmp_path)
    assert pairs.api_port(api, website) == 5050


def test_only_the_published_copy_calls_the_api_by_its_public_path(tmp_path):
    service = Service(name="a", type="frontend", source=tmp_path, backend="a-api")
    script = tmp_path / "main.js"
    write(script, "a='http://localhost:8000';b=`ws://127.0.0.1:8000/ws`;c='http://localhost:4200'")
    assert pairs.connect(tmp_path, service) == {"http://localhost:8000", "ws://127.0.0.1:8000"}
    assert script.read_text() == "a='/api';b=`/api/ws`;c='http://localhost:4200'"
    service.api_strip_prefix = False
    write(script, "a='http://localhost:8000/api/users'")
    pairs.connect(tmp_path, service)
    assert script.read_text() == "a='/api/users'"


def test_a_website_around_its_api_does_not_publish_the_code(store, tmp_path, quiet_hosting):
    source = tmp_path / "shop"
    write(source / "index.html", "shop")
    write(source / "backend/main.py", API)
    Manager(store).host_pair(
        {"name": "shop", "kind": "frontend", "source": source, "share": "local"},
        {"source": source / "backend", "port": 8123},
    )
    live = store.site("shop") / "live"
    assert [path.name for path in live.iterdir()] == ["index.html"]
    assert (store.site("shop-api") / "live/main.py").is_file()


@pytest.fixture
def shop(store, tmp_path, local_nginx, free_port):
    source = tmp_path / "shop"
    write(source / "frontend/index.html", "<script>fetch('http://localhost:8000/users')</script>v1")
    write(source / "backend/main.py", API)
    steps = []
    manager = Manager(store)
    manager.host_pair(
        {"name": "shop", "kind": "frontend", "source": source / "frontend", "share": "local"},
        {"source": source / "backend", "port": free_port},
        lambda *step: steps.append(step),
    )
    assert steps == [
        ("api", "prepare"),
        ("api", "start"),
        ("website", "prepare"),
        ("website", "start"),
    ]
    assert "http://localhost:8000" in manager.notes[0]

    def ask(path="/api/users"):
        port = store.resolve("shop").local_port
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as answer:
            return answer.read().decode()

    return source, ask


def test_a_website_and_its_api_live_as_one_project(store, shop):
    source, ask = shop
    assert ask("/") == "<script>fetch('/api/users')</script>v1"
    assert json.loads(ask()) == ["v1", "/users", 1]
    assert describe(store, store.resolve("shop-api"))["part_of"] == "shop"

    # Only the website changes. Going back must not change the API's version too.
    write(source / "frontend/index.html", "v2")
    Manager(store).deploy_pair("shop")
    write(source / "backend/main.py", API.replace("v1", "v3"))
    write(source / "frontend/index.html", "v3")
    Manager(store).deploy_pair("shop")
    Manager(store).deploy_pair("shop")
    assert (ask("/"), json.loads(ask())) == ("v3", ["v3", "/users", 2])
    Manager(store).deploy_pair("shop", rollback=True)
    # What visitors saved stays, with both versions.
    assert (ask("/"), json.loads(ask())) == ("v2", ["v1", "/users", 3])
    times = {describe(store, s)["released_at"] for s in store.services().values()}
    assert len(times) == 1
    Manager(store).deploy_pair("shop", rollback=True)
    assert (ask("/"), json.loads(ask())) == ("v3", ["v3", "/users", 4])

    Manager(store).lifecycle_pair("shop", "stop")
    assert {s.status for s in store.services().values()} == {"stopped"}
    Manager(store).lifecycle_pair("shop", "start")
    assert json.loads(ask())[2] == 5
    Manager(store).remove_pair("shop")
    assert store.services() == {}


def test_a_broken_part_leaves_both_as_they_were(store, shop):
    source, ask = shop
    write(source / "backend/main.py", API.replace("v1", "v2"))
    (source / "frontend/index.html").unlink()
    with pytest.raises(SpeiiError):
        Manager(store).deploy_pair("shop")
    assert json.loads(ask())[0] == "v1"
    assert not (store.site("shop-api") / "candidate").exists()
    write(source / "frontend/index.html", "v2")
    write(source / "backend/main.py", "raise SystemExit('broken')")
    with pytest.raises(SpeiiError):
        Manager(store).deploy_pair("shop")
    assert json.loads(ask())[0] == "v1"
    assert "v1" in ask("/")


def test_the_api_goes_back_when_the_website_fails_last(store, shop, monkeypatch):
    source, ask = shop
    assert json.loads(ask())[2] == 1
    write(source / "backend/main.py", API.replace("v1", "v2"))
    write(source / "frontend/index.html", "v2")
    publish = Manager.publish

    def fail_for_the_website(self, change):
        if change.service.type == "frontend":
            raise SpeiiError("no")
        publish(self, change)
        assert json.loads(ask()) == ["v2", "/users", 2]

    monkeypatch.setattr(Manager, "publish", fail_for_the_website)
    with pytest.raises(SpeiiError):
        Manager(store).deploy_pair("shop")
    assert json.loads(ask()) == ["v1", "/users", 3]
    assert "v1" in ask("/")
    monkeypatch.setattr(Manager, "publish", publish)
    Manager(store).deploy_pair("shop")
    assert (ask("/"), json.loads(ask())) == ("v2", ["v2", "/users", 4])


def test_an_api_is_not_left_behind_without_its_website(store, tmp_path, quiet_hosting):
    write(tmp_path / "backend/main.py", API)
    (tmp_path / "frontend").mkdir()
    with pytest.raises(SpeiiError):
        Manager(store).host_pair(
            {"name": "shop", "kind": "frontend", "source": tmp_path / "frontend", "share": "local"},
            {"source": tmp_path / "backend", "port": 8124},
        )
    assert store.services() == {}
    assert not store.site("shop-api").exists()
