"""A project keeps using the database that is already on the user's computer."""

import json
import os
import shutil
import socket
import sys
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from speiihosting import databases, packages
from speiihosting.api import plain
from speiihosting.databases import Database, DatabaseMonitor, understand
from speiihosting.detection import explain
from speiihosting.inspection import describe
from speiihosting.log_search import Entry, hint
from speiihosting.manager import Manager
from speiihosting.process import Worker, ensure_daemon, stop_daemon
from speiihosting.storage import read_json

CONNECTOR = "import mysql.connector\n"
MYSQL = ("MySQL", True, 3306)


def seen(tmp_path, files, env=""):
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    (tmp_path / ".env").write_text(env)
    found, notes = understand(tmp_path, databases.own_settings(tmp_path))
    return [(d.kind, d.local, d.port, d.name, d.sure) for d in found], notes


@pytest.mark.parametrize(
    "files,env,expected",
    [
        ({}, "DATABASE_URL=mysql+pymysql://root:pw@localhost/shop", [(*MYSQL, "shop", True)]),
        ({}, "DATABASE_URL=postgresql://me:p%40w@127.0.0.1:5433/shop?sslmode=disable",
         [("PostgreSQL", True, 5433, "shop", True)]),
        ({}, "MONGO_URI=mongodb+srv://me:pw@cluster0.abc.mongodb.net/shop",
         [("MongoDB", False, 27017, "shop", True)]),
        # Laravel
        ({}, "DB_CONNECTION=mysql\nDB_HOST=127.0.0.1\nDB_PORT=3306\nDB_DATABASE=shop\nDB_USERNAME=root",
         [(*MYSQL, "shop", True)]),
        ({}, "DB_CONNECTION=sqlite\nDB_HOST=127.0.0.1\nDB_PORT=3306", []),
        ({}, "MARIADB_HOST=localhost\nMARIADB_DATABASE=shop", [(*MYSQL, "shop", True)]),
        ({}, "PGHOST=localhost\nPGDATABASE=shop", [("PostgreSQL", True, 5432, "shop", True)]),
        # Only the code knows what kind it is, or where.
        ({"app.py": "import psycopg2"}, "DB_HOST=localhost\nDB_NAME=shop",
         [("PostgreSQL", True, 5432, "shop", True)]),
        ({"app.py": CONNECTOR + "c = mysql.connector.connect(host='10.0.0.9', user='a')"}, "DB_NAME=shop",
         [("MySQL", False, 3306, "shop", True)]),
        ({"app.py": "print(1)"}, "DB_HOST=localhost\nDB_NAME=shop", []),
        # The names that beginners choose.
        ({}, "HOST=localhost\nUSER=root\nPASSWORD=\nDATABASE=shop\nPORT=3306", [(*MYSQL, "shop", True)]),
        # Typed in the code.
        ({"app.py": CONNECTOR + "db = mysql.connector.connect(\n  host='localhost',\n  user='root',\n"
          "  password='',\n  database='shop')"}, "", [(*MYSQL, "shop", True)]),
        ({"app.py": "from flask_mysqldb import MySQL\napp.config['MYSQL_HOST'] = 'localhost'\n"
          "app.config['MYSQL_DB'] = 'shop'"}, "", [(*MYSQL, "shop", True)]),
        ({"web/settings.py": "DATABASES = {'default': {'ENGINE': 'django.db.backends.mysql',\n"
          "'NAME': 'shop', 'USER': 'root', 'HOST': 'localhost', 'PORT': '3307'}}"}, "",
         [("MySQL", True, 3307, "shop", True)]),
        ({"server.js": "const mysql = require('mysql2');\nconst db = mysql.createConnection({\n"
          "  host: 'localhost', user: 'root', database: 'shop' });\napp.listen(3000);"}, "",
         [(*MYSQL, "shop", True)]),
        ({"db.js": "import mysql from 'mysql2/promise';\nconst dbConfig = { host: 'localhost', "
          "database: 'shop' };\nconst pool = mysql.createPool(dbConfig);"}, "", [(*MYSQL, "shop", True)]),
        ({"db.js": "const mongoose = require('mongoose');\n"
          "mongoose.connect('mongodb://127.0.0.1:27017/shop');"}, "",
         [("MongoDB", True, 27017, "shop", True)]),
        ({"prisma/schema.prisma": 'datasource db {\n  provider = "postgresql"\n'
          '  url = env("DATABASE_URL")\n}'}, "", [("PostgreSQL", True, 5432, "", True)]),
        # Only a package: it can be unused, so nothing is claimed.
        ({"app.py": "import pymongo"}, "", [("MongoDB", True, 27017, "", False)]),
        # The address of the website is not the address of the database.
        ({"app.py": "import pymysql\ndef db():\n  return pymysql.connect(**settings)\n"
          "app.run(host='10.0.0.9', port=3306)"}, "", [(*MYSQL, "", False)]),
        ({"app.py": "import pymysql\nU = 'mysql+pymysql://%s:%s@%s/%s' % parts"}, "", [(*MYSQL, "", False)]),
        # Settings that the code reads, with a value to use without them.
        ({"app.py": "import os, pymysql\npymysql.connect(host=os.getenv('SERVER_DB', 'localhost'),\n"
          "  port=int(os.environ.get('NR', 3307)), database=os.environ['SHOP'])"}, "SHOP=tea",
         [("MySQL", True, 3307, "tea", True)]),
        ({"app.py": "import os, pymysql\npymysql.connect(host=os.getenv('SERVER_DB', 'localhost'))"},
         "SERVER_DB=10.0.0.9", [("MySQL", False, 3306, "", True)]),
        ({"a.js": "const { Pool } = require('pg');\nconst p = new Pool({ host: process.env.H || 'localhost',"
          "\n  port: Number(process.env.P) || 5433, database: process.env.D ?? 'shop' });"}, "",
         [("PostgreSQL", True, 5432, "shop", True)]),
        ({"app.py": CONNECTOR + "import smtplib\nmail = dict(host='smtp.gmail.com')\n"}, "",
         [(*MYSQL, "", False)]),
        # Not a database program.
        ({"app.py": "import sqlite3\nsqlite3.connect('app.db')\nURL = 'sqlite:///app.db'"}, "", []),
        ({"app.py": "# DB = 'mysql://root@localhost/shop'\nprint(1)"}, "", []),
        ({"node_modules/mysql2/index.js": "require('mysql2')", "index.js": "1"}, "", []),
    ],
)  # fmt: skip
def test_the_database_is_found(tmp_path, files, env, expected):
    assert seen(tmp_path, files, env)[0] == expected


@pytest.mark.parametrize(
    "text",
    ["db((" * 120_000, "config = " + " " * 490_000, "a" * 490_000, "db" * 240_000, "\n" * 490_000,
     "mysql://" * 60_000, "process.env.A || " * 28_000, "import " + "a, " * 160_000],
    ids=["brackets", "spaces", "letters", "db", "lines", "addresses", "settings", "imports"],
)  # fmt: skip
def test_bundled_code_does_not_keep_the_app_busy(text):
    start = time.monotonic()
    texts = [databases.COMMENT.sub("", "import pymysql\n" + text)]
    databases.advice(texts, {}, databases.find(texts, {}))
    assert time.monotonic() - start < 3


def test_a_settings_file_that_cannot_be_read_does_not_stop_the_add_screen(tmp_path):
    (tmp_path / "app.py").write_text("import flask, pymysql")
    (tmp_path / ".env").write_bytes(b"DB_HOST=\xff\xfe\x00")
    assert explain(tmp_path)["databases"][0]["kind"] == "MySQL"


@pytest.mark.parametrize(
    "files,env,words",
    [
        ({}, "HOST=localhost\nPORT=3306\nDATABASE=shop", "DB_PORT"),
        ({}, "HOST=sql.example.com\nDATABASE=shop", "DB_HOST"),
        ({}, "HOST=shop.example.com\nSECRET=x", None),
        ({}, "PORT=5000\nDB_PORT=3306\nDB_HOST=localhost", None),
        ({"app.py": "import pymysql"}, "DB_HOST=db", "Docker"),
        ({"app.py": "import os\nURL = os.environ['DATABASE_URL']"}, "", "reads DATABASE_URL"),
        ({"app.py": "import os\nURL = os.getenv('DATABASE_URL') or 'sqlite:///a.db'"}, "", None),
        ({"app.py": "import os\nH = os.getenv('DB_HOST', 'localhost')"}, "", None),
        ({"a.js": "const url = process.env.MONGO_URI;"}, "", "reads MONGO_URI"),
        ({"a.js": "const host = process.env.DB_HOST || 'localhost';"}, "", None),
        ({"a.js": "const key = process.env.API_KEY;"}, "", None),
        (
            {"a.js": "const url = process.env.MONGO_URI;"},
            "MONGO_URI=mongodb://localhost/shop",
            None,
        ),
    ],
)
def test_settings_that_only_work_while_developing_are_explained(tmp_path, files, env, words):
    _, notes = seen(tmp_path, files, env)
    assert len(notes) == bool(words)
    if words:
        assert words in notes[0]


class Server:
    """Stands in for a database: a port that accepts connections and keeps them open."""

    def __init__(self, port=0):
        self.port, self.clients, self.socket = port, [], None
        self.start()

    def start(self):
        self.socket = socket.socket()
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(("127.0.0.1", self.port))
        self.socket.listen()
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self.serve, args=(self.socket,), daemon=True).start()

    def serve(self, listener):
        while True:
            try:
                client, _ = listener.accept()
                self.clients.append(client)
                client.sendall(b"ready")
            except OSError:
                return

    def stop(self):
        if self.socket:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.socket.close()
        for client in self.clients:
            client.close()
        self.socket, self.clients = None, []


@pytest.fixture
def server():
    value = Server()
    yield value
    value.stop()


def test_running_off_and_connected(server, monkeypatch):
    database = Database("MySQL", port=server.port, name="shop")
    assert databases.state_of(database, set(), set()) == "running"
    assert databases.state_of(database, {("127.0.0.1", server.port)}, set()) == "connected"
    online = Database("MySQL", "db.example.com", 3306)
    assert databases.state_of(online, {("127.0.0.1", 3306)}, set()) == "online"
    assert databases.state_of(online, {("203.0.113.7", 3306)}, set()) == "connected"
    assert databases.state_of(Database("MySQL", "db", 3306), set(), {3306}) == "unknown"
    server.stop()
    assert databases.state_of(database, set(), set()) == "off"
    here = [("XAMPP", (os.getcwd(),)), ("MAMP", ("/nowhere",))]
    monkeypatch.setattr(databases, "STARTERS", here)
    assert databases.how_to_start(database) == "Start MySQL in XAMPP."
    assert databases.how_to_start(Database("PostgreSQL")) == "Start PostgreSQL."
    monkeypatch.setattr(databases, "STARTERS", [*here, ("Laragon", (os.getcwd(),))])
    assert databases.how_to_start(database) == "Start MySQL."


APP = """import os, socket
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer
# mysql.connector is what it would import
keep = socket.create_connection((os.environ["DB_HOST"], int(os.environ["DB_PORT"])), 5)
assert keep.recv(9) == b"ready"
class Server(HTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *values): pass
Server(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
"""


def until(check, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(0.1)
    raise AssertionError("It did not happen in time")


def test_a_hosted_project_and_its_database(store, tmp_path, server, free_port, monkeypatch):
    monkeypatch.setattr(databases, "STARTERS", ())
    source = tmp_path / "shop"
    source.mkdir()
    (source / "main.py").write_text(APP)
    (source / ".env").write_text(
        f"DB_CONNECTION=mysql\nDB_HOST=127.0.0.1\nDB_PORT={server.port}\nDB_NAME=shop\n"
        "DB_PASSWORD=TOP-SECRET\n"
    )
    manager = Manager(store)

    def host():
        return manager.host("backend", source, name="shop", port=free_port, install=False)

    def state():
        found = describe(store, store.services()["shop"], disk=False)["databases"]
        return found[0]["state"] if found else None

    # Off: the reason is the database, in words that help.
    server.stop()
    with pytest.raises(Exception) as error:
        host()
    words = (
        "shop stopped right after it started. MySQL is not running on this computer. Start MySQL."
    )
    assert plain(str(error.value)).startswith(words)
    # On: nothing to set up, the project's own settings are enough.
    server.start()
    service = host()
    assert httpx.get(f"http://127.0.0.1:{free_port}", trust_env=False).text == "ok"
    until(lambda: state() == "connected")
    shown = describe(store, service, disk=False)
    assert shown["databases"] == [
        {
            "kind": "MySQL",
            "name": "shop",
            "local": True,
            "port": server.port,
            "state": "connected",
            "sure": True,
            "help": "",
        }
    ]
    assert databases.lines(store, service) == ['Database: MySQL "shop", running.']
    # The password stays where the user put it.
    runtime = (store.home / "runtime.json").read_text()
    assert "TOP-SECRET" not in runtime + json.dumps(shown)
    assert "databases" in json.loads(runtime)["services"]["shop"]
    # The computer restarts, and the database is started later.
    stop_daemon(store)
    server.stop()
    ensure_daemon(store)
    until(lambda: state() == "off")
    server.start()
    until(lambda: state() == "connected")
    status = until(
        lambda: (
            read_json(store.home / "runtime.json", {})["services"]["shop"]["health"]["status"]
            == "healthy"
        )
    )
    assert status


def test_a_project_starts_at_once_when_its_database_is_back(store, tmp_path, server):
    worker = Worker(store, "shop", [sys.executable, "-c", "raise SystemExit(1)"], tmp_path, 1)
    worker.streak, worker.crashed, worker.retry_at = 9, True, time.monotonic() + 300
    service = SimpleNamespace(
        command=["x"], isolation="process", generation=1, model_copy=lambda deep: service
    )
    monitor = DatabaseMonitor()
    monitor.known["shop"] = ((1, 0), [Database("MySQL", port=server.port)], [])
    server.stop()
    try:

        def look():
            monitor.next_at = 0
            return monitor.poll(store, {"shop": service}, {"shop": worker})

        until(lambda: databases.waits(look().get("shop")))
        assert worker.crashed  # it still waits
        server.start()
        until(lambda: not databases.waits(look()["shop"]))
        assert (worker.streak, worker.crashed, worker.retry_at) == (0, False, 0.0)
    finally:
        monitor.close()
        worker.stop()


def test_the_add_screen_knows_the_database(tmp_path, server):
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend/index.html").write_text("page")
    (tmp_path / "backend/main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    # One .env for both parts, as many projects have.
    (tmp_path / ".env").write_text(f"DB_CONNECTION=mysql\nDB_HOST=localhost\nDB_PORT={server.port}")
    found = explain(tmp_path)["pair"]
    assert [item["state"] for item in found["api"]["databases"]] == ["running"]
    assert found["website"]["databases"] == []
    server.stop()
    assert explain(tmp_path)["pair"]["api"]["databases"][0]["state"] == "off"


@pytest.mark.parametrize(
    "code,settings,expected",
    [
        ("import MySQLdb, flask_pymongo", (), ["flask-pymongo", "mysqlclient"]),
        ("import pymysql", (), ["pymysql[rsa]"]),
        ("import psycopg", (), ["psycopg[binary]"]),
        ("from flaskext.mysql import MySQL", (), ["flask-mysql"]),
        ("import sqlalchemy", ("mysql+pymysql://root@localhost/a",), ["pymysql[rsa]", "sqlalchemy"]),
        ("import sqlalchemy\nU='postgresql://localhost/a'", (), ["psycopg2-binary", "psycopg[binary]", "sqlalchemy"]),
        ("import sqlalchemy\nU='mysql+mysqlconnector://localhost/a'", (), ["mysql-connector-python", "sqlalchemy"]),
        ("import sqlalchemy", ("mysql+mysqldb://localhost/a",), ["mysqlclient", "sqlalchemy"]),
        ("import sqlalchemy", ("mysql+stranger://localhost/a",), ["sqlalchemy"]),
        ("import requests", ("mysql+pymysql://root@localhost/a",), ["requests"]),
        ("import pymysql\npymysql.install_as_MySQLdb()\nE='django.db.backends.mysql'", (), ["pymysql[rsa]"]),
        ("import django\nE='django.db.backends.postgresql'", (), ["django", "psycopg2-binary"]),
    ],
)  # fmt: skip
def test_the_packages_for_a_database_are_installed(tmp_path, code, settings, expected):
    (tmp_path / "app.py").write_text(code)
    assert packages.needed(tmp_path, settings) == (expected, [])


@pytest.mark.parametrize(
    "line,words",
    [
        ("mysql.connector.errors.DatabaseError: 2003 (HY000): Can't connect to MySQL server on 'localhost:3306' (10061)", "XAMPP"),
        ("pymysql.err.OperationalError: (2003, \"Can't connect to MySQL server on 'localhost' ([Errno 61] Connection refused)\")", "XAMPP"),
        ("Error: connect ECONNREFUSED 127.0.0.1:3306", "XAMPP"),
        ('connection to server at "localhost" (::1), port 5432 failed: Connection refused', "computer. Start it."),
        ("MongooseServerSelectionError: connect ECONNREFUSED 127.0.0.1:27017", "computer. Start it."),
        ("Error: connect ECONNREFUSED 10.0.0.5:3306", "another program"),
        ("Error: connect ECONNREFUSED 127.0.0.1:8000", "another program"),
        ("(1045, \"Access denied for user 'root'@'localhost' (using password: NO)\")", "password"),
        ("pymongo.errors.OperationFailure: Authentication failed., full error: {}", "password"),
        ("Exception: Can not find valid pkg-config name.", "sudo apt install"),
        ("(1049, \"Unknown database 'shop'\")", "no database shop"),
        ('FATAL:  database "shop" does not exist', "no database shop"),
        ("(1146, \"Table 'shop.orders' doesn't exist\")", "Create it first"),
        ('relation "orders" does not exist', "Create it first"),
        ("2006 (HY000): MySQL server has gone away", "Press Restart"),
        ("RuntimeError: 'cryptography' package is required for sha256_password", "cryptography"),
        ("ModuleNotFoundError: No module named 'MySQLdb'", "mysqlclient"),
        ("ModuleNotFoundError: No module named 'psycopg'", "psycopg[binary]"),
    ],
)  # fmt: skip
def test_database_errors_are_explained(line, words):
    assert words in hint(Entry(0, "error", line))


def test_other_errors_are_not_blamed_on_the_database():
    assert not hint(Entry(0, "error", "smtplib.SMTPAuthenticationError: Authentication failed."))


def test_a_package_that_may_be_unused_is_not_blamed(store, tmp_path, monkeypatch):
    monkeypatch.setattr(databases, "STARTERS", ())
    monkeypatch.setattr(databases, "is_open", lambda port, known: False)
    service = SimpleNamespace(
        name="shop", type="backend", external=False, isolation="process", env_allow=[]
    )
    live = store.site("shop") / "live"
    live.mkdir(parents=True)
    (live / "app.py").write_text("import pymongo")
    words = plain(databases.explain_stop(store, service))
    assert words == (
        "shop stopped right after it started. If it needs MongoDB: that is not running. "
        "Start MongoDB. Then try again. If it stops again, its messages show why."
    )
    (live / "app.py").write_text("print(1)")
    assert databases.explain_stop(store, service) is None


REAL = """import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
db = SQLAlchemy(app)
@app.get("/")
def orders():
    with db.engine.begin() as connection:
        connection.execute(text("create table if not exists speii_orders(name varchar(20))"))
        connection.execute(text("insert into speii_orders values ('tea')"))
        return str(connection.execute(text("select count(*) from speii_orders")).scalar())
"""


@pytest.mark.parametrize("kind", ["MYSQL", "POSTGRES"])
def test_a_real_database_works_without_setting_anything_up(store, tmp_path, kind, free_port):
    """Runs where SPEII_TEST_MYSQL or SPEII_TEST_POSTGRES names a database to try, as on GitHub."""
    address = os.environ.get(f"SPEII_TEST_{kind}")
    if not address:
        pytest.skip("no real database here")
    source = tmp_path / "shop"
    source.mkdir()
    (source / "app.py").write_text(REAL)
    (source / ".env").write_text(f"DATABASE_URL={address}\n")
    found = explain(source)["databases"]
    assert [(item["local"], item["state"]) for item in found] == [(True, "running")]
    service = Manager(store).host("dynamic", source, name="shop", port=free_port)
    with httpx.Client(base_url=f"http://127.0.0.1:{free_port}", trust_env=False) as web:
        first = int(web.get("/").text)
        # The project folder and the hosted project share one database.
        assert int(web.get("/").text) == first + 1
    shown = until(lambda: describe(store, service, disk=False)["databases"])
    assert shown[0]["state"] in {"running", "connected"}


def test_an_express_project_finds_a_real_mysql(store, tmp_path, free_port):
    address = os.environ.get("SPEII_TEST_MYSQL")
    if not address or not shutil.which("npm"):
        pytest.skip("no real database here")
    source = tmp_path / "shop"
    source.mkdir()
    (source / "package.json").write_text(
        json.dumps({"name": "shop", "scripts": {"start": "node index.js"},
                    "dependencies": {"express": "^4.21.0", "mysql2": "^3.11.0"}})
    )  # fmt: skip
    url = address.replace("mysql+pymysql:", "mysql:")
    (source / "index.js").write_text(
        "const express = require('express'), mysql = require('mysql2/promise');\n"
        f"const pool = mysql.createPool('{url}'), app = express();\n"
        "app.get('/', async (q, r) => r.send(String((await pool.query('select 6*7 as n'))[0][0].n)));\n"
        "app.listen(process.env.PORT, '127.0.0.1');\n"
    )
    assert explain(source)["databases"][0]["state"] == "running"
    service = Manager(store).host("dynamic", source, name="shop", port=free_port)
    assert httpx.get(f"http://127.0.0.1:{free_port}", trust_env=False).text == "42"
    # The pool keeps its connection, so this is proof.
    until(lambda: describe(store, service, disk=False)["databases"][0]["state"] == "connected")
