import json
import os
import sqlite3
import urllib.request

import pytest

from speiihosting import saved
from speiihosting.api import plain
from speiihosting.config import SpeiiError
from speiihosting.manager import Manager
from speiihosting.projects import copy_source

APP = """import os, sqlite3, json
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer
VERSION = "v1"
os.makedirs("uploads", exist_ok=True)
class Server(HTTPServer):
    def server_bind(self):  # Without looking up this computer's name, which can hang.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        database = sqlite3.connect("app.db")
        database.execute("create table if not exists orders(name)")
        database.execute("insert into orders values(?)", (self.path,))
        database.commit(); database.close()
        open("uploads" + self.path, "w").write(VERSION)
        self.do_GET()
    def do_GET(self):
        names = []
        if os.path.exists("app.db"):
            database = sqlite3.connect("app.db")
            names = [row[0] for row in database.execute("select name from orders")]
            database.close()
        body = json.dumps([VERSION, names, sorted(os.listdir("uploads"))]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *values): pass
Server(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
"""


def write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())


@pytest.fixture
def releases(tmp_path):
    """A project folder, the running release made from it, and a function that makes the next."""
    source, live = tmp_path / "source", tmp_path / "live"
    source.mkdir()

    def release(target=live):
        copy_source(source, target)
        saved.record(target)
        return target

    return source, live, lambda: release(tmp_path / "next")


def files(root):
    return {
        path.relative_to(root).as_posix(): path.read_text(errors="replace")
        for path in root.rglob("*")
        if path.is_file() and path.name != saved.RECORD
    }


def test_an_update_keeps_what_the_app_wrote_and_takes_the_new_code(releases, tmp_path):
    source, live, update = releases
    write(source / "app.py", "v1")
    write(source / "static/style.css", "v1")
    write(source / "static/logo.png", "v1")
    write(source / "old-page.html", "deleted in v2")
    write(source / "words.db", "read only, v1")
    write(source / "visits.json", "0")
    write(source / "uploads/example.png", "example")
    copy_source(source, live)
    saved.record(live)
    # The app runs: it writes data, and also things that are not data.
    write(live / "app.db", "orders")
    write(live / "visits.json", "1234")
    write(live / "uploads/cat.png", "cat")
    write(live / "uploads/homework.py", "from a student")
    write(live / "dist/uploads/dog.png", "dog")
    write(live / "static/style.css", "made again while running")
    for junk in ("server.pid", "__pycache__/app.pyc", ".next/server/page.json", "dist/old.js"):
        write(live / junk, "junk")
    # The next version of the project.
    (source / "old-page.html").unlink()
    write(source / "app.py", "version 2")
    write(source / "static/style.css", "version 2")
    write(source / "static/logo.png", "version 2")
    write(source / "words.db", "read only, version 2")
    candidate = update()
    assert saved.carry(live, candidate) == []
    assert files(candidate) == {
        "app.py": "version 2",
        "static/style.css": "version 2",
        "static/logo.png": "version 2",
        "words.db": "read only, version 2",
        "visits.json": "1234",
        "uploads/example.png": "example",
        "app.db": "orders",
        "uploads/cat.png": "cat",
        "uploads/homework.py": "from a student",
        "dist/uploads/dog.png": "dog",
    }
    # It is still known as saved by the app, so the update after this keeps it too.
    assert saved.saved(candidate) >= {"app.db", "visits.json", "uploads/cat.png"}
    assert files(live)["app.db"] == "orders"


def test_the_user_hears_when_their_own_database_was_not_used(releases):
    source, live, update = releases
    write(source / "app.db", "from my computer")
    copy_source(source, live)
    saved.record(live)
    write(live / "app.db", "what visitors saved")
    write(source / "app.db", "from my computer, later")
    candidate = update()
    assert saved.carry(live, candidate) == ["app.db"]
    assert files(candidate) == {"app.db": "what visitors saved"}


def test_a_database_moves_as_a_whole(releases):
    """Parts of two databases in one folder are a broken database."""
    source, live, update = releases
    write(source / "app.db", "main, from my computer")
    write(source / "bot.session", b"SQLite format 3\0 from my computer")
    copy_source(source, live)
    saved.record(live)
    # New rows can be in the -wal file only.
    write(live / "app.db-wal", "rows")
    write(live / "app.db-shm", "index")
    write(live / "bot.session", b"SQLite format 3\0 running")
    write(live / "level/CURRENT", "MANIFEST-9")
    write(live / "level/MANIFEST-9", "running")
    write(live / "level/000009.log", "running")
    write(source / "app.db-journal", "from my computer")
    write(source / "bot.session-journal", "from my computer")
    write(source / "level/CURRENT", "MANIFEST-1")
    write(source / "level/MANIFEST-1", "from my computer")
    candidate = update()
    saved.carry(live, candidate)
    assert files(candidate) == {
        "app.db": "main, from my computer",
        "app.db-wal": "rows",
        "app.db-shm": "index",
        "bot.session": "SQLite format 3\0 running",
        "level/CURRENT": "MANIFEST-9",
        "level/MANIFEST-9": "running",
        "level/000009.log": "running",
    }


def test_only_reading_a_database_does_not_make_it_the_apps_own(releases):
    source, live, _ = releases
    write(source / "words.db", "shipped")
    copy_source(source, live)
    saved.record(live)
    write(live / "words.db-wal", "")
    write(live / "words.db-shm", "index")
    assert saved.saved(live) == set()


def test_the_first_update_after_an_older_version_keeps_data_too(releases):
    source, live, update = releases
    write(source / "app.py", "v2")
    for name in ("app.db", "instance/site.sqlite3", "static/uploads/cat.png", "deleted.txt"):
        write(live / name)
    candidate = update()
    saved.carry(live, candidate)
    assert set(files(candidate)) == {
        "app.py",
        "app.db",
        "instance/site.sqlite3",
        "static/uploads/cat.png",
    }


def test_a_removed_app_that_saved_nothing_leaves_nothing(releases, tmp_path):
    source, live, _ = releases
    write(source / "style.css", "v1")
    copy_source(source, live)
    saved.record(live)
    write(live / "style.css", "made again while running")
    saved.put_aside(live, tmp_path / "kept")
    assert not (tmp_path / "kept").exists()
    write(live / "app.db", "orders")
    saved.put_aside(live, tmp_path / "kept")
    assert files(tmp_path / "kept") == {"app.db": "orders"}


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file permissions")
def test_data_that_cannot_be_read_stops_the_update(releases):
    source, live, update = releases
    write(source / "app.py", "v1")
    copy_source(source, live)
    saved.record(live)
    write(live / "uploads/cat.png")
    candidate = update()
    (live / "uploads").chmod(0)
    try:
        with pytest.raises(SpeiiError, match="Could not keep what your app saved"):
            saved.carry(live, candidate)
    finally:
        (live / "uploads").chmod(0o700)


def test_a_real_site_keeps_its_database_through_every_change(store, tmp_path, free_port):
    source = tmp_path / "shop"
    source.mkdir()
    main = source / "main.py"
    main.write_text(APP)
    manager = Manager(store)
    site = store.site("shop")

    def host(**values):
        manager.host(
            "backend", source, name="shop", port=free_port, auto_port=True, install=False, **values
        )

    def ask(path=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{store.resolve('shop').port}{path or '/'}",
            method="POST" if path else "GET",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    def update(version, **values):
        text = main.read_text()
        before, _, after = text.partition('VERSION = "')
        main.write_text(f'{before}VERSION = "{version}{after[after.index(chr(34)) :]}')
        manager.notes.clear()
        manager.deploy("shop", install=False, **values)

    host()
    assert ask("/ann") == ["v1", ["/ann"], ["ann"]]
    update("v2")
    update("v3")
    assert ask() == ["v3", ["/ann"], ["ann"]]
    assert manager.notes == []

    # A version that does not start leaves everything as it was.
    with pytest.raises(SpeiiError):
        broken(main, manager)
    assert ask("/bob") == ["v3", ["/ann", "/bob"], ["ann", "bob"]]

    # Going back takes the older code, with the newest data.
    manager.deploy("shop", install=False, rollback=True)
    assert ask() == ["v2", ["/ann", "/bob"], ["ann", "bob"]]
    (site / "live/uploads/ann").unlink()
    manager.deploy("shop", install=False, rollback=True)
    assert ask() == ["v3", ["/ann", "/bob"], ["bob"]]

    # A database in the project folder does not replace it, and the user hears that.
    with sqlite3.connect(source / "app.db") as database:
        database.execute("create table orders(name)")
        database.execute("insert into orders values('mine')")
    database.close()
    update("v5")
    assert ask() == ["v5", ["/ann", "/bob"], ["bob"]]
    assert "app.db" in manager.notes[0]
    assert plain(manager.notes[0]).endswith("To use it, choose Reset saved data.")

    # Unless they ask for it, and that can be undone.
    update("v6", reset_data=True)
    assert ask() == ["v6", ["mine"], []]
    manager.deploy("shop", install=False, rollback=True)
    assert ask() == ["v5", ["/ann", "/bob"], ["bob"]]

    # Removing keeps it for the next time, unless the user says to delete it.
    manager.remove("shop")
    assert [path.name for path in site.iterdir()] == ["kept"]
    with pytest.raises(SpeiiError, match="reuse-data"):
        host()
    manager.notes.clear()
    host(reuse_data=True)
    assert ask() == ["v6", ["/ann", "/bob"], ["bob"]]
    assert "app.db and uploads/bob" in manager.notes[0]
    assert not (site / "kept").exists()
    manager.remove("shop", purge_data=True)
    assert not site.exists()


def broken(main, manager):
    good = main.read_text()
    main.write_text("open('app.db', 'w').write('broken'); raise SystemExit(1)\n")
    try:
        manager.deploy("shop", install=False)
    finally:
        main.write_text(good)
