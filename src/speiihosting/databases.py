"""Know the database a project uses. It is the user's own: nothing here starts, stops or changes it.

Three places tell which one it is, and each misses something: the settings, the code, and
the connections of the running project. Passwords are never kept, shown or written down.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psutil

from .config import Service, SpeiiError
from .packages import read_text
from .security import app_values

PORTS = {"MySQL": 3306, "PostgreSQL": 5432, "MongoDB": 27017, "SQL Server": 1433}
# Also used by a second installation of the same database.
NUMBERS = {
    **{port: "MySQL" for port in (3306, 3307, 3308)},
    **{port: "PostgreSQL" for port in (5432, 5433, 5434)},
    **{port: "MongoDB" for port in (27017, 27018)},
    1433: "SQL Server",
}
WORDS = {
    "mysql": "MySQL",
    "mysql2": "MySQL",
    "mysqli": "MySQL",
    "mariadb": "MySQL",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "postgis": "PostgreSQL",
    "pgsql": "PostgreSQL",
    "pg": "PostgreSQL",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "mssql": "SQL Server",
    "sqlsrv": "SQL Server",
    "sqlserver": "SQL Server",
}
DRIVERS = {
    "MySQL": "mysql.connector pymysql MySQLdb mariadb aiomysql flask_mysqldb flaskext.mysql "
    "mysql mysql2 mysql2/promise promise-mysql",
    "PostgreSQL": "psycopg2 psycopg asyncpg pg8000 pg postgres pg-promise",
    "MongoDB": "pymongo motor mongoengine flask_pymongo mongodb mongoose",
    "SQL Server": "pymssql mssql tedious",
}
DRIVER = {name: kind for kind, names in DRIVERS.items() for name in names.split()}
# The names that Docker Compose files give a database. They mean nothing outside Docker.
DOCKER = {"db", "database", "mysql", "mariadb", "postgres", "postgresql", "mongo", "mongodb"}
# Programs that bring MySQL, and where they are. Their users start it in such a window.
STARTERS = (
    ("XAMPP", ("C:/xampp/mysql", "D:/xampp/mysql", "/opt/lampp/bin", "/Applications/XAMPP")),
    ("Laragon", ("C:/laragon/bin/mysql", "D:/laragon/bin/mysql")),
    ("WampServer", ("C:/wamp64/bin", "C:/wamp/bin")),
    ("MAMP", ("C:/MAMP/bin/mysql", "/Applications/MAMP")),
)

ADDRESS = re.compile(
    r"\b(mysql|mariadb|postgres|postgresql|mongodb|mssql)(?:\+\w+)?://[^\s\"'`<>]+", re.IGNORECASE
)
IMPORT = re.compile(
    r"^[ \t]*(?:from[ \t]+([\w.]+)|import[ \t]+([\w., \t]+))|(?:require\(|\bfrom|\bimport)\s*[\"']([\w@./-]+)[\"']",
    re.MULTILINE,
)
# Django's ENGINE, and how Sequelize, TypeORM, Knex and Prisma name it.
CHOSEN = re.compile(
    r"django\.(?:db|contrib\.gis\.db)\.backends\.(\w+)"
    r"|\b(?:dialect|client|type|provider)[\"']?\s*[:=]\s*[\"'](\w+)[\"']"
)
COMMENT = re.compile(r"^[ \t]*(?:#|//).*$", re.MULTILINE)
# What can hold an address that is typed in the code. Bundled code has words without an end,
# so the lengths are limited here.
CONNECTS = re.compile(
    r"\b(?:connect|create_?(?:connection|pool)|Client|Pool|Sequelize|DataSource|DATABASES"
    r"|\w{0,30}(?:config|conn|db)\w{0,30})\s*(?:=\s*(?:dict\s*)?|:\s*)?(?=[({])",
    re.IGNORECASE,
)
TYPED = {
    "host": re.compile(r"\b(?:host|server)[\"']?\s*[:=]\s*[\"']([^\"'\s]+)", re.IGNORECASE),
    "port": re.compile(r"\bport[\"']?\s*[:=]\s*(?:\w+\()?[\"']?(\d{4,5})\b", re.IGNORECASE),
    "name": re.compile(
        r"\b(?i:database|db|dbname|db_name)[\"']?\s*[:=]\s*[\"']([\w-]+)[\"']"
        r"|[\"']NAME[\"']\s*:\s*[\"']([\w-]+)[\"']"
    ),
}
# app.config["MYSQL_HOST"] = "localhost", as Flask-MySQLdb wants it
FLASK = re.compile(r"MYSQL_(HOST|PORT|DB)[\"']\]\s*=\s*[\"']?([\w.-]+)")
# Where the code reads a setting, and what it uses without one.
READS = re.compile(
    r"(?:os\.)?(?:getenv|environ\.get)\(\s*[\"'](\w+)[\"']\s*(?:,\s*[\"']?([^\"'\n)]*)[\"']?\s*)?\)"
    r"(?:\s*or\s*[\"']([^\"'\n]*)[\"'])?"
    r"|(?:os\.)?environ\[\s*[\"'](\w+)[\"']\s*\]"
    r"|process\.env\.(\w+)(?:\s*(?:\|\||\?\?)\s*[\"']?([^\"'\n,;)}]*)[\"']?)?"
)
# Names in a settings file, such as DB_HOST, MYSQLHOST or POSTGRES_DB.
PREFIX = r"(?:DB|DATABASE|SQL|MYSQL|MARIADB|PG|POSTGRES|POSTGRESQL|MONGO|MONGODB|MSSQL)_?"
SETTING = {
    "host": re.compile(PREFIX + r"(?:HOST|HOSTNAME|SERVER)$"),
    "port": re.compile(PREFIX + r"PORT$"),
    "name": re.compile(r"DATABASE$|" + PREFIX + r"(?:NAME|DATABASE|DB|DBNAME)$"),
    "kind": re.compile(PREFIX + r"(?:CONNECTION|ENGINE|TYPE|DIALECT|DRIVER|CLIENT)$"),
}
# Where the code reads a setting and names no other value to use without it.
NEEDED = re.compile(
    r"environ\[\s*[\"'](\w+)[\"']\s*\]"
    r"|(?:getenv|environ\.get)\(\s*[\"'](\w+)[\"']\s*\)(?!\s*or\b)"
    r"|process\.env\.(\w+)(?!\w|\s*(?:\|\||\?\?))"
    r"|^[ \t]*url\s*=\s*env\(\s*\"(\w+)\"",  # Prisma
    re.MULTILINE,
)
NAME = r"[\w-]{1,64}"
ENV_FILES = (".env", ".env.production", ".env.local")
SECONDS = 10
# While a project waits for its database, look more often.
WAITING_SECONDS = 2


@dataclass(frozen=True)
class Database:
    kind: str
    host: str = "127.0.0.1"
    port: int = 0
    name: str = ""
    # False when only the code's packages say so, and the address is the usual one.
    sure: bool = True

    @property
    def local(self) -> bool:
        return is_local(self.host)

    @property
    def title(self) -> str:
        return f'{self.kind} "{self.name}"' if self.name else self.kind


def is_local(host: str) -> bool:
    host = host.strip("[]").lower()
    if host in {"", "localhost", "0.0.0.0", "::"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def number(text: object) -> int:
    value = int(str(text)) if str(text).isdecimal() else 0
    return value if value < 65536 else 0


def from_address(address: str) -> Database | None:
    """A database address such as mysql://root:secret@localhost/shop."""
    try:
        parts = urlsplit(address.strip())
        kind = WORDS.get(parts.scheme.split("+")[0].lower())
        if not kind:
            return None
        # MongoDB can name several computers. The first is enough to recognize it.
        place = parts.netloc.rpartition("@")[2].split(",")[0]
        found = re.fullmatch(r"(\[[^\]]*\]|[^:]*)(?::(\d+))?", place)
        if not found or re.search(r"[{$%]", found[1]):
            return Database(kind, port=PORTS[kind], sure=False)  # filled in by the code
        name = unquote(parts.path.strip("/"))
        return Database(
            kind,
            found[1].strip("[]") or "127.0.0.1",
            number(found[2]) or PORTS[kind],
            name if re.fullmatch(NAME, name) else "",
        )
    except ValueError:
        return None


def from_settings(values: dict[str, str]) -> list[Database]:
    """The kind or the host can be empty here: then only the code knows it."""
    found = [database for value in values.values() if (database := from_address(value or ""))]
    fields: dict[str, str] = {}
    kinds = []
    for key, value in values.items():
        for field, pattern in SETTING.items():
            if value and pattern.fullmatch(key.upper()):
                fields.setdefault(field, value.strip())
                kinds += [kind for word, kind in WORDS.items() if key.lower().startswith(word)]
    if number(values.get("PORT")) in NUMBERS:  # Beginners often leave the DB_ out.
        fields = {"port": values["PORT"], "host": values.get("HOST") or "", **fields}
    chosen = re.split(r"[.+]", fields.get("kind", "").lower())
    if found or not fields or "sqlite" in fields.get("kind", "").lower():
        return found
    port = number(fields.get("port"))
    kind = next((WORDS[word] for word in reversed(chosen) if word in WORDS), "")
    kind = kind or NUMBERS.get(port) or next(iter(kinds), "")
    name = fields.get("name", "")
    return [Database(kind, fields.get("host", ""), port, name if re.fullmatch(NAME, name) else "")]


def sources(folder: Path) -> list[str]:
    from .pairs import code

    texts = [COMMENT.sub("", text) for text in code(folder)]
    schema = folder / "prisma/schema.prisma"
    if schema.is_file():
        texts.append(COMMENT.sub("", read_text(schema)))
    return texts


def filled_in(text: str, values: dict[str, str]) -> str:
    """The code with the settings that it reads in their place."""

    def put(match: re.Match) -> str:
        name = match[1] or match[4] or match[5]
        value = values.get(name) or match[2] or match[3] or match[6]
        return f'"{value.strip()}"' if value and '"' not in value else match[0]

    return READS.sub(put, text)


def inside(text: str) -> str:
    """What stands between this bracket and the one that closes it."""
    depth = 0
    for position, letter in enumerate(text[:1500]):
        depth += (letter in "({[") - (letter in ")}]")
        if depth == 0:
            return text[: position + 1]
    return ""


def typed_in(text: str) -> dict[str, str]:
    """The address that is typed where this code connects."""
    for start in islice(CONNECTS.finditer(text), 300):
        part = inside(text[start.end() :])
        if TYPED["host"].search(part):
            return {
                field: next(filter(None, match.groups()))
                for field, pattern in TYPED.items()
                if (match := pattern.search(part))
            }
    return {{"DB": "name"}.get(key, key.lower()): value for key, value in FLASK.findall(text)}


def from_code(texts: list[str]) -> list[Database]:
    found = []
    for text in texts:
        found += [
            database for match in ADDRESS.finditer(text) if (database := from_address(match[0]))
        ]
        chosen = {WORDS.get((match[1] or match[2]).lower()) for match in CHOSEN.finditer(text)}
        imported = set()
        for match in IMPORT.finditer(text):
            for part in (match[1] or match[2] or match[3]).split(","):
                module = part.split()[0] if part.strip() else ""
                imported.add(DRIVER.get(module) or DRIVER.get(module.split(".")[0]))
        kinds = (chosen | imported) - {None}
        typed = typed_in(text) if kinds else {}
        for kind in kinds:
            port = number(typed.get("port"))
            found.append(
                Database(
                    kind,
                    typed.get("host", "127.0.0.1"),
                    port if NUMBERS.get(port) == kind else PORTS[kind],
                    typed.get("name", ""),
                    sure=kind in chosen or "host" in typed,
                )
            )
    return [database for database in found if database.sure] or found


def find(texts: list[str], values: dict[str, str]) -> list[Database]:
    """The databases that this project is made for. `values` are its settings."""
    typed = from_code([filled_in(text, values) for text in texts])
    found = []
    for database in from_settings(values):
        same = [other for other in typed if database.kind in {"", other.kind}]
        other = same[0] if same else Database(database.kind)
        if other.kind:
            found.append(
                replace(
                    database,
                    kind=other.kind,
                    host=database.host or other.host,
                    port=database.port
                    or (other.port if not database.host else 0)
                    or PORTS[other.kind],
                    name=database.name or other.name,
                )
            )
    unique: dict[tuple, Database] = {}
    for database in found or typed:
        place = ("" if database.local else database.host.lower(), database.port)
        if place not in unique or (database.name and not unique[place].name):
            unique[place] = database
    return list(unique.values())


def advice(texts: list[str], values: dict[str, str], found: list[Database]) -> list[str]:
    """What works while developing, but not when SpeiiHosting runs the project."""
    notes = []
    taken = []
    if values.get("DATABASE") and not is_local(values.get("HOST") or ""):
        taken.append("HOST")
    if number(values.get("PORT")) in NUMBERS:
        taken.append("PORT")
    for name in taken:
        if not any(SETTING[name.lower()].fullmatch(key.upper()) for key in values):
            notes.append(
                f"Your settings use the name {name} for the database. SpeiiHosting needs {name} "
                f"for the website, so the database is not found. Name it DB_{name}, in your code "
                "too."
            )
    for host in sorted({database.host.lower() for database in found} & DOCKER):
        notes.append(
            f'The database address "{host}" only works inside Docker. Use 127.0.0.1 instead.'
        )
    missing = {
        name
        for text in texts
        for match in NEEDED.finditer(text)
        for name in match.groups()
        if name and name not in values and re.fullmatch(PREFIX + "(?:URL|URI|HOST)", name)
    }
    if missing:
        notes.append(
            f"Your code reads {' and '.join(sorted(missing)[:2])}, which is in no .env file. "
            "If it needs that, put it in Secret settings."
        )
    return notes


def understand(folder: Path, values: dict[str, str]) -> tuple[list[Database], list[str]]:
    texts = sources(folder)
    found = find(texts, values)
    return found, advice(texts, values, found)


def own_settings(folder: Path) -> dict[str, str]:
    values = {}
    for name in ENV_FILES:
        try:
            if (folder / name).is_file():
                values |= app_values(folder / name)
        except (OSError, ValueError):
            continue  # Hosting says what is wrong with it. Looking must not fail.
    return values


# ---- is it running? -----------------------------------------------------------
def open_ports() -> set[int]:
    """Ports that programs on this computer listen on, without connecting to them."""
    try:
        return {c.laddr.port for c in psutil.net_connections("tcp") if c.status == "LISTEN"}
    except (psutil.Error, OSError):
        return set()  # macOS shows them to an administrator only


def is_open(port: int, known: set[int] | None = None) -> bool:
    if port in (open_ports() if known is None else known):
        return True
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.3)
                if sock.connect_ex((address, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def how_to_start(database: Database) -> str:
    """Name the program only when exactly one is there that brings this database."""
    names = [name for name, places in STARTERS if any(Path(place).exists() for place in places)]
    if database.kind == "MySQL" and len(names) == 1:
        return f"Start MySQL in {names[0]}."
    return f"Start {database.kind}."


def state_of(database: Database, used: set[tuple[str, int]], ports: set[int]) -> str:
    if database.host.lower() in DOCKER:
        return "unknown"
    if any(port == database.port and is_local(ip) == database.local for ip, port in used):
        return "connected"
    if not database.local:
        return "online"
    return "running" if is_open(database.port, ports) else "off"


def show(database: Database, state: str) -> dict:
    """What the window and the command line may see. Nothing secret is in here."""
    return {
        "kind": database.kind,
        "name": database.name,
        "local": database.local,
        "port": database.port,
        "state": state,
        "sure": database.sure,
        "help": how_to_start(database) if state == "off" else "",
    }


def look(folder: Path, values: dict[str, str] | None = None) -> dict:
    """For a project folder that is not hosted yet."""
    values = {**own_settings(folder), **(values or {})}
    (found, notes), ports = understand(folder, values), open_ports()
    return {
        "databases": [show(database, state_of(database, set(), ports)) for database in found],
        "advice": notes,
    }


def settings_of(store, service: Service) -> tuple[Path, dict[str, str]]:
    from .security import safe_environment

    live = store.site(service.name) / "live"
    allowed = {
        key: value
        for key, value in safe_environment(service.env_allow).items()
        if key.upper() in {name.upper() for name in service.env_allow}
    }
    return live, {**allowed, **own_settings(live), **app_values(store.env_file(service.name))}


def lines(store, service: Service) -> list[str]:
    """The same for the command line."""
    words = {"off": "not running", "unknown": "address not found", "online": "not on this computer"}
    try:
        folder, values = settings_of(store, service)
        found, notes = understand(folder, values)
    except (SpeiiError, OSError, ValueError):
        return []
    shown = [(database, show(database, state_of(database, set(), set()))) for database in found]
    return [
        f"Database: {database.title}, {words.get(item['state'], item['state'])}. {item['help']}".strip()
        for database, item in shown
        if item["sure"] or item["state"] != "off"
    ] + notes


def explain_stop(store, service: Service) -> str | None:
    """Why a project stopped at once, when its database is off. None when that is not it."""
    if service.type == "frontend" or service.external or service.isolation == "podman":
        return None
    try:
        found, _ = understand(*settings_of(store, service))
    except (SpeiiError, OSError, ValueError):
        return None
    for database in found:
        if state_of(database, set(), set()) == "off":
            start = f"{how_to_start(database)} Then try again."
            if not database.sure:  # It can also be a package that is not used.
                start = f"If it needs {database.kind}: that is not running. {start}"
            else:
                start = f"{database.kind} is not running on this computer. {start}"
            return (
                f"{service.name} stopped right after it started. {start} "
                f"If it stops again, its messages show why: speiihos logs {service.name}."
            )
    return None


class DatabaseMonitor:
    """Looks in the background, so the supervisor never waits for it."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speii-database")
        self.pending: Future | None = None
        self.next_at = 0.0
        # What each project was made for, and which version and settings that was read from.
        self.known: dict[str, tuple[tuple, list[Database], list[str]]] = {}
        self.states: dict[str, dict] = {}
        self.seen: set[tuple[str, int]] = set()

    def poll(self, store, services: dict[str, Service], workers: dict) -> dict[str, dict]:
        now = time.monotonic()
        programs = {
            name: service
            for name, service in services.items()
            if name in workers and service.command and service.isolation == "process"
        }
        if self.pending and self.pending.done():
            before, self.states = self.states, self.pending.result()
            self.pending = None
            for name, state in self.states.items():
                if name in workers and waits(before.get(name)) and not waits(state):
                    workers[name].try_now()
        versions = {(name, service.generation) for name, service in programs.items()}
        if not self.pending and programs and (now >= self.next_at or versions != self.seen):
            self.seen = versions
            waiting = any(
                waits(state) and name in workers and workers[name].process is None
                for name, state in self.states.items()
            )
            self.next_at = now + (WAITING_SECONDS if waiting else SECONDS)
            running = {
                name: (service.model_copy(deep=True), workers[name].record.get("pid"))
                for name, service in programs.items()
            }
            self.pending = self.pool.submit(self.check, store, running)
        return {name: state for name, state in self.states.items() if name in programs}

    def check(self, store, running: dict[str, tuple[Service, int | None]]) -> dict[str, dict]:
        states, ports = {}, open_ports()
        for name, (service, pid) in running.items():
            try:
                known = self.known.get(name)
                secret = store.env_file(name)
                version = (service.generation, secret.stat().st_mtime if secret.exists() else 0)
                if not known or known[0] != version:
                    known = (version, *understand(*settings_of(store, service)))
                    self.known[name] = known
                used = connections(pid)
                found = known[1]
                # A connection is proof, also when the settings and the code said nothing.
                places = {(database.local, database.port) for database in found}
                extra = {
                    port for ip, port in used if is_local(ip) and (True, port) not in places
                } & NUMBERS.keys()
                found = [*found, *(Database(NUMBERS[port], port=port) for port in sorted(extra))]
                shown = [show(database, state_of(database, used, ports)) for database in found]
                if any(item["sure"] for item in shown):
                    shown = [item for item in shown if item["sure"] or item["state"] != "off"]
                states[name] = {"databases": shown, "advice": known[2]}
            except (SpeiiError, OSError, ValueError, psutil.Error):
                states[name] = {"databases": [], "advice": []}
        self.known = {name: value for name, value in self.known.items() if name in running}
        return states

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)


def waits(state: dict | None) -> bool:
    return any(item["state"] == "off" for item in (state or {}).get("databases", ()))


def connections(pid: int | None) -> set[tuple[str, int]]:
    """Where a running project and the programs it started are connected to."""
    if not pid:
        return set()
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except psutil.Error:
        return set()
    found = set()
    for process in processes:
        try:
            # The name before psutil 6, which can be installed too.
            read = getattr(process, "net_connections", None) or process.connections
            found |= {
                (c.raddr.ip.removeprefix("::ffff:"), c.raddr.port)
                for c in read("tcp")
                if c.status == "ESTABLISHED" and c.raddr
            }
        except (psutil.Error, OSError):
            continue
    return found
