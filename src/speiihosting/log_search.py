"""Search the logs of a project by time, level, source and words, as Grafana does with Loki."""

from __future__ import annotations

import json
import re
import shlex
import threading
import time
from bisect import bisect_left, bisect_right
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, unquote

from .config import Service
from .log_reader import LogReader
from .process import OURS

LEVELS = ("error", "warning", "info")
KEEP = 30_000  # Entries of one log in memory.
IDLE_SECONDS = 120
TOGETHER = 1.5  # Seconds between two lines of the same message.

COLORS = re.compile(r"\x1b(?:\[[0-9;?]*[A-Za-z]|\][^\x07]*\x07)")
STAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{3}|\.\d{6})?(?:Z|[+-]\d\d:\d\d)) ?")
STAMPS = re.compile(STAMP.pattern, re.M)

# ---- levels -----------------------------------------------------------------
WORD = re.compile(
    r"(?<![\w-])(?:(CRITICAL|FATAL|ERROR|ERR)|(WARNING|WARN|WRN)"
    r"|(INFO|INF|DEBUG|DBG|TRACE|NOTICE))(?![\w-])"
)
START = re.compile(
    r"[\[(<]?(?:(critical|fatal|error)|(warning|warn)|(info|debug|trace|notice))[\])>:]", re.I
)
NPM = re.compile(r"npm (?:(error|err!)|(warn)|(info|notice))\s", re.I)
EXCEPTION = re.compile(
    r"(?:Uncaught (?:\(in promise\) )?)?(?:[\w$]+\.)*[\w$]*(?:Error|Exception)(?: \[[^\]]+\])?(?::|$)"
)
FAILURE = re.compile(
    r"Traceback \(most recent|Unhandled|Uncaught|panic:|(?:Failed|Cannot|Could not|Unable to)\s"
    r"|error during |Build failed|.*\berror TS\d+"
)
ANY_WARNING = re.compile(r".{0,80}\b\w*Warning:")
REQUEST = re.compile(r'"?([A-Z]{3,7}) (\S+)(?: HTTP/[\d.]+)?"?\s+(?:-\s+)?(\d{3})(?!\d)')
# A line such as morgan's "GET /users 200 3.1 ms" has no HTTP/1.1 in it.
PLAIN_REQUEST = re.compile(r"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) /\S* \d{3}(?!\d)")
# The time and level that a program writes itself. The page shows them already.
OWN_START = re.compile(
    r"(?:\[?\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?\]?[\s:-]*)?"
    r"(?:\[?(?:INFO|WARNING|WARN|ERROR|DEBUG|CRITICAL|INF|WRN|ERR)\]?(?::|\s-|(?<=\]))?\s+)?"
)
MARKS = re.compile(r"^(?:(?:\[?(?:ERROR|FATAL|CRITICAL)\]?|[✘✖X]|npm (?:error|ERR!))[:\s]+)+")
NAMED = re.compile(r"([\w.]+) - (?:INFO|WARNING|ERROR|DEBUG|CRITICAL) - ")
CHAINED = ("During handling of the above", "The above exception was")
FINE = ("Started", "Stopped")

# ---- where an error comes from ------------------------------------------------
PYTHON_FRAME = re.compile(r'File "([^"]+)", line (\d+)(?:, in ([^\n]+))?')
SCRIPT_FRAME = re.compile(
    r"(?:^|\n)\s*(?:at (?:async )?(?:([^\n(]+?) \()?|([^\n@]*)@)"
    r"((?:[a-z-]+:/{2,3}|[A-Za-z]:\\|/)?[^\s()]+?):(\d+)(?::\d+)?\)?(?=\s|$)"
)
SOURCE_LINE = re.compile(
    r"(?:^|\n|\s)((?:[\w@.-]+[/\\])*[\w@.-]+\.(?:tsx?|jsx?|mjs|cjs|vue|svelte|s?css|html|py))"
    r"[:(](\d+)"
)
LIBRARY = re.compile(r"site-packages|node_modules|[/\\]lib[/\\]python|[/\\]Lib[/\\]|<frozen|^node:")
RELEASE = re.compile(r".*[/\\](?:live|candidate|workspace|previous)[/\\]")

ACCESS = re.compile(
    r'(\S+) \S+ \S+ \[([^\]]+)\] "((?:[^"\\]|\\.)*)" (\d{3}) (?:\d+|-) '
    r'"(?:[^"\\]|\\.)*" "((?:[^"\\]|\\.)*)"(?: (\d+\.\d+))?'
)
MONTHS = {
    name: number
    for number, name in enumerate(
        ("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split(), start=1
    )
}


@dataclass(slots=True)
class Entry:
    time: float | None
    level: str
    text: str
    title: str = ""
    where: str = ""
    # A request: method, path, status, milliseconds, visitor and browser.
    request: dict | None = None
    page: str = ""
    lines: int = 1
    last: float | None = None
    tracing: bool = False  # Inside a Python traceback, before its last line.
    gap: bool = False
    number: int = 0
    search: str = field(default="", repr=False)


@lru_cache(maxsize=4096)
def moment(stamp: str) -> float | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


@lru_cache(maxsize=4096)
def access_moment(stamp: str) -> float | None:
    """01/Jan/2027:22:31:04 +0700, without the computer's language that strptime needs."""
    try:
        day, month, rest = stamp.split("/", 2)
        year, hour, minute, rest = rest.split(":", 3)
        second, zone = rest.split(" ")
        offset = timedelta(hours=int(zone[:3]), minutes=int(zone[0] + zone[3:]))
        return datetime(
            int(year), MONTHS[month], int(day), int(hour), int(minute), int(second),
            tzinfo=timezone(offset),
        ).timestamp()  # fmt: skip
    except (ValueError, KeyError):
        return None


def status_level(status: int) -> str:
    return "error" if status >= 500 else "warning" if status >= 400 else "info"


def request_in(line: str) -> re.Match | None:
    if "HTTP/" in line or PLAIN_REQUEST.match(line):
        return REQUEST.search(line[:600])
    return None


def level_of(line: str) -> str:
    """What kind of message this is, in the ways that common tools write it."""
    if line.startswith(OURS):
        return "info" if line[len(OURS) :].startswith(FINE) else "error"
    if request := request_in(line):
        return status_level(int(request[3]))
    found = START.match(line) or NPM.match(line) or WORD.search(line[:140])
    if found:
        return LEVELS[found.lastindex - 1]
    if EXCEPTION.match(line) or FAILURE.match(line):
        return "error"
    return "warning" if ANY_WARNING.match(line) else "info"


def structured(line: str) -> tuple[str, str] | None:
    """Level and message of a log line that is JSON, such as pino's."""
    if not (line.startswith("{") and line.endswith("}")):
        return None
    try:
        value = json.loads(line)
    except ValueError:
        return None
    level = value.get("level", value.get("severity", value.get("levelname")))
    message = value.get("msg", value.get("message", value.get("event")))
    if level is None or not isinstance(message, str):
        return None
    if isinstance(level, (int, float)):
        return LEVELS[0 if level >= 50 else 1 if level >= 40 else 2], message
    first = str(level).lower()[:3]
    return {"err": "error", "cri": "error", "fat": "error", "war": "warning"}.get(
        first, "info"
    ), message


def short_path(path: str) -> str:
    """The file as the user knows it, not where the hosted copy is."""
    path = re.sub(r"^[a-z-]+:/{2,3}[^/]*/?", "", path).partition("?")[0]
    if RELEASE.match(path):
        return RELEASE.sub("", path).replace("\\", "/")
    parts = re.split(r"[/\\]", path)
    return "/".join(parts[-3:]) if len(parts) > 4 else path.replace("\\", "/")


def locate(text: str) -> str:
    """File and line of the user's own code that an error points to."""
    frames = PYTHON_FRAME.findall(text)
    if frames:
        own = [frame for frame in frames if not LIBRARY.search(frame[0])]
        path, line, name = (own or frames)[-1]
        name = "" if name in {"", "<module>"} else f" in {name.strip()}"
        return f"{short_path(path)}, line {line}{name}"
    frames = SCRIPT_FRAME.findall(text)
    if frames:
        own = [frame for frame in frames if not LIBRARY.search(frame[2])]
        path, line = (own or frames)[0][2:]
        return f"{short_path(path)}, line {line}"
    found = SOURCE_LINE.search(text)
    return f"{short_path(found[1])}, line {found[2]}" if found else ""


def without_start(line: str) -> str:
    return NAMED.sub(r"\1: ", line[OWN_START.match(line).end() :], count=1)


def describe(entry: Entry) -> None:
    """Title and place of an error that can have many lines."""
    lines = entry.text.split("\n")
    title = lines[0]
    if "Traceback (most recent" in entry.text:
        # Python puts the reason last. Exceptions that caused it come before.
        title = next(
            (line for line in reversed(lines) if line and line[0] not in " \t"), title
        )  # fmt: skip
    elif len(lines) > 1:
        title = next((line for line in lines if EXCEPTION.match(line.strip())), title)
    entry.title = MARKS.sub("", without_start(title.strip()))[:400]
    entry.where = locate(entry.text)


def brief(text: str) -> str:
    """An error without the steps inside libraries, and with the user's own file names."""
    shown: list[str] = []
    hidden = 0
    skipping = False
    for line in text.split("\n"):
        frame = line.lstrip().startswith(('File "', "at "))
        if frame:
            skipping = bool(LIBRARY.search(line) or "node:" in line)
        elif not line.startswith("    "):
            skipping = False
        if skipping:
            hidden += frame
            continue
        if hidden:
            shown.append(f"  … {hidden} step{'s' if hidden > 1 else ''} inside libraries")
            hidden = 0
        shown.append(re.sub(r'(?<=[" (])[^" (]*[/\\]live[/\\]', "", line))
    if hidden:
        shown.append(f"  … {hidden} step{'s' if hidden > 1 else ''} inside libraries")
    return "\n".join(shown)


def browser_name(agent: str) -> str:
    browser = next(
        (
            name
            for mark, name in (
                ("FBA", "Facebook app"),
                ("Telegram", "Telegram"),
                ("Edg", "Edge"),
                ("OPR/", "Opera"),
                ("SamsungBrowser", "Samsung browser"),
                ("Firefox/", "Firefox"),
                ("CriOS", "Chrome"),
                ("Chrome/", "Chrome"),
                ("Safari/", "Safari"),
            )
            if mark in agent
        ),
        "",
    )
    system = next(
        (
            name
            for mark, name in (
                ("Windows", "Windows"),
                ("Android", "Android"),
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Mac OS", "Mac"),
                ("Linux", "Linux"),
            )
            if mark in agent
        ),
        "",
    )
    if re.search(r"bot|crawl|spider", agent, re.I) or not browser:
        return agent[:60] if agent != "-" else ""
    return f"{browser} on {system}" if system else browser


class Stream:
    """One log file. It is read once; after that, only its new lines are."""

    def __init__(self, path: Path):
        self.path = path
        self.reader = LogReader(path)
        self.resets = 0
        self.entries: deque[Entry] = deque(maxlen=KEEP)
        self.rest = ""
        self.used = 0.0
        self.opened = False
        self.count = 0

    def push(self, entry: Entry) -> None:
        self.count += 1
        entry.number = self.count
        self.entries.append(entry)

    def update(self) -> deque[Entry]:
        self.used = time.monotonic()
        text = self.reader.read_new()
        if not self.opened or self.reader.resets != self.resets:
            # A rotated file holds lines that were written since the last look.
            self.opened, self.resets = True, self.reader.resets
            self.entries.clear()
            self.rest = ""
            try:
                older = self.path.with_name(self.path.name + ".1")
                self.feed(older.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
            self.rest = ""
        self.feed(text)
        return self.entries

    def feed(self, text: str) -> None:
        lines = (self.rest + text).split("\n")
        self.rest = lines.pop()
        for line in lines:
            self.add(COLORS.sub("", line).rstrip())

    def add(self, line: str) -> None:
        raise NotImplementedError


class Messages(Stream):
    """What a program or a build printed."""

    def add(self, line: str) -> None:
        stamp = STAMP.match(line)
        when = moment(stamp[1]) if stamp else None
        if stamp and when is not None:
            line = line[stamp.end() :]
        last = self.entries[-1] if self.entries else None
        if last is None and not line:
            return
        if when is None and last is not None:
            when = last.last
        if not line.strip():
            last.gap = True
            return
        if last is not None and self.continues(last, line, when):
            last.text += ("\n\n" if last.gap else "\n") + line
            last.gap, last.last = False, when
            last.lines += 1
            if last.level == "error":
                describe(last)
            last.search = ""
            return
        data = structured(line)
        entry = Entry(when, data[0] if data else level_of(line), line, last=when)
        if data:
            entry.title = data[1][:400]
            if entry.level == "error":
                entry.where = locate(line.replace("\\n", "\n"))
        elif entry.level == "error":
            entry.tracing = line.startswith("Traceback (most recent")
            describe(entry)
        else:
            entry.title = without_start(line)[:400]
        found = None if data else request_in(line)
        if found:
            entry.request = {
                "method": found[1],
                "path": found[2],
                "status": int(found[3]),
            }
            entry.title = f"{found[1]} {found[2]}"
        self.push(entry)

    @staticmethod
    def continues(last: Entry, line: str, when: float | None) -> bool:
        if last.lines >= 400 or (when or 0) - (last.last or 0) > TOGETHER:
            return False
        if last.tracing and line[0] not in " \t":
            last.tracing = False  # The line that says what went wrong.
            return True
        if line[0] in " \t" or line[0] in "})]":
            return True
        if last.level != "error":
            # Node.js shows the line of code first, then the error.
            if EXCEPTION.match(line) and re.search(r"\n\s*\^+\s*$", last.text):
                last.level = "error"
                return True
            return False
        if line.startswith("Traceback (most recent"):
            # It belongs to the line before it, unless that is another traceback.
            last.tracing = "Traceback (most recent" not in last.text or last.text.rsplit("\n", 1)[
                -1
            ].startswith(CHAINED)
            return last.tracing
        return line.startswith((*CHAINED, "Node.js v")) or bool(
            EXCEPTION.match(line) and last.text.rstrip().endswith("^")
        )


class Requests(Stream):
    """Nginx's list of requests."""

    def add(self, line: str) -> None:
        found = ACCESS.match(line)
        if not found:
            return
        address, stamp, request, status, agent, seconds = found.groups()
        method, _, rest = request.partition(" ")
        path = unquote(rest.rpartition(" HTTP/")[0] or rest)[:600]
        if not path.startswith("/"):
            # Not a web request, such as a scanner that speaks another language.
            method, path = "", request[:100]
        self.push(
            Entry(
                access_moment(stamp),
                status_level(int(status)),
                f"{method} {path} {status}".strip(),
                title=f"{method} {path}".strip(),
                request={
                    "method": method,
                    "path": path,
                    "status": int(status),
                    "ms": round(float(seconds) * 1000) if seconds else None,
                    "visitor": address,
                    "browser": browser_name(agent),
                },
            )
        )


class Browsers(Stream):
    """Errors that happened in visitors' browsers, sent by errors.js through Nginx."""

    def add(self, line: str) -> None:
        try:
            value = json.loads(line)
            sent = {key: item[0] for key, item in parse_qs(str(value["args"])).items()}
            message = sent["m"].strip()
        except (ValueError, KeyError, TypeError):
            return
        message = message.removeprefix("Uncaught ").removeprefix("ERROR ")
        stack = sent.get("s", "")
        entry = Entry(
            moment(str(value.get("time", ""))),
            "error",
            f"{message}\n{stack}" if stack and not stack.startswith(message) else stack or message,
            title=message.split("\n")[0][:400],
            page=sent.get("p", "")[:300],
        )
        entry.where = locate("\n" + stack) if stack else ""
        browser = browser_name(str(value.get("agent", "")))
        entry.page = " · ".join(filter(None, (entry.page, browser)))
        self.push(entry)


KINDS = {
    "app": (Messages, "log"),
    "build": (Messages, "build.log"),
    "tunnel": (Messages, "tunnel.log"),
    "visitors": (Requests, "access.log"),
    "requests": (Requests, "access.log"),
    "browser": (Browsers, "browser.log"),
}


def sources_of(name: str, services: dict[str, Service]) -> list[tuple[str, str, object]]:
    """The logs that belong to one part of a project: kind, file owner, and which entries."""
    service = services.get(name)
    found: list[tuple[str, str, object]] = []
    if service is None:  # It is being added right now.
        return [("app", name, None), ("build", name, None)]
    if service.type != "frontend":
        path = service.health.path if service.health else None
        found.append(("app", name, path and (lambda e: not health_check(e, path))))
    if service.type == "frontend":
        found.append(("browser", name, None))
    if service.type in {"frontend", "dynamic"}:
        prefix = service.api_prefix if service.backend else None
        found.append(("visitors", name, prefix and (lambda e: not below(e, prefix))))
    for other in services.values():
        if other.backend == name:
            found.append(("requests", other.name, lambda e, p=other.api_prefix: below(e, p)))
    found.append(("build", name, None))
    if service.quick_tunnel:
        found.append(("tunnel", name, None))
    return found


def health_check(entry: Entry, path: str) -> bool:
    """A look by this program whether the service still answers, every few seconds."""
    request = entry.request
    return bool(
        request
        and request["method"] == "GET"
        and request["path"] == path
        and re.search(r"127\.0\.0\.1|::1|^GET ", entry.text)
    )


def below(entry: Entry, prefix: str) -> bool:
    path = entry.request["path"].partition("?")[0]
    return path == prefix or path.startswith(prefix + "/")


# ---- asking -------------------------------------------------------------------
STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400)
BARS = 60

HINTS = (
    (r"No module named '_?MySQLdb'", "Add mysqlclient to requirements.txt, then update."),
    (r"No module named 'psycopg'", "Add psycopg[binary] to requirements.txt, then update."),
    (r"No module named 'psycopg2", "Add psycopg2-binary to requirements.txt, then update."),
    (
        r"Can not find valid pkg-config name|mysql_config: not found|mysql_config not found",
        "mysqlclient needs more on Ubuntu. Run in a terminal: sudo apt install pkg-config "
        "build-essential default-libmysqlclient-dev. Then update.",
    ),
    (
        r"No module named '([\w.]+)'",
        "Python does not have {0}. Add its package to requirements.txt, then update.",
    ),
    (
        r"Cannot find (?:module|package) '([^'./][^']*)'",
        "{0} is not installed. Run npm install {0} in your project folder, then update.",
    ),
    (
        r"(?:No matching distribution found for|satisfies the requirement) ([\w.\[\]-]+)",
        "pip did not find {0} in the version you ask for. Check its line in requirements.txt.",
    ),
    (
        r"404 Not Found - GET https://registry\.npmjs\.org/(\S+)",
        "npm has no package with the name {0}. Check package.json.",
    ),
    (
        r"^Could not load /",
        "The file is missing or has another name. Capital letters count.",
    ),
    (r"KeyError: '([A-Z][A-Z0-9_]+)'", "If {0} is a secret setting, add it in Secret settings."),
    (
        r"(?i)Access denied for user '|password authentication failed for user"
        r"|(?:mongo|OperationFailure).*authentication failed",
        "The database refused the user name or the password. Check them in your .env file or in "
        "Secret settings.",
    ),
    (
        r"Unknown database '([^']+)'",
        "There is no database {0}. Create it first, for example in phpMyAdmin.",
    ),
    (
        r"database \"([^\"]+)\" does not exist",
        "There is no database {0}. Create it first, for example in pgAdmin.",
    ),
    (
        r"Table '([^']+)' doesn't exist|relation \"([^\"]+)\" does not exist",
        "This table does not exist in the database. Create it first.",
    ),
    (
        r"server has gone away|Lost connection to MySQL|MySQL Connection not available"
        r"|server closed the connection unexpectedly|connection already closed",
        "Your code kept an old connection to the database. Press Restart. To stop this for good, "
        "connect again for each request.",
    ),
    (
        r"'cryptography' package is required",
        "Add cryptography to requirements.txt, then update.",
    ),
    (
        r"(?i)(?:refused|can't connect).*(?:localhost|127\.0\.0\.1|::1).{0,20}\b3306\b"
        r"|(?:localhost|127\.0\.0\.1|::1).{0,20}\b3306\b.*refused"
        r"|can't connect to (?:local )?mysql server.*(?:localhost|127\.0\.0\.1|socket)",
        "MySQL is not running on this computer. Start it, for example in XAMPP.",
    ),
    (
        r"(?i)(?:refused|can't connect).*(?:localhost|127\.0\.0\.1|::1).{0,20}\b(?:5432|27017)\b"
        r"|(?:localhost|127\.0\.0\.1|::1).{0,20}\b(?:5432|27017)\b.*refused",
        "The database is not running on this computer. Start it.",
    ),
    (
        r"ECONNREFUSED|Connection refused|actively refused|Can't connect to (?:MySQL|server)",
        "Your code could not reach another program, such as a database. Check its address and "
        "that it is running.",
    ),
    (r"no such table: ([\w.]+)", "The table {0} does not exist. Create it when your app starts."),
    (r"EADDRINUSE|[Aa]ddress already in use", "Another program uses this port."),
    (r"getaddrinfo|ENOTFOUND|Name or service not known", "An internet address was not found."),
)
REQUEST_HINTS = {
    502: "The API did not answer. It was starting, or it had stopped.",
    503: "The API was stopped.",
    504: "The API took too long to answer.",
    413: "The upload was larger than the limit in Settings.",
}


def hint(entry: Entry) -> str:
    if entry.request and "ms" in entry.request:
        return REQUEST_HINTS.get(entry.request["status"], "")
    for pattern, text in HINTS:
        if found := re.search(pattern, entry.text):
            return text.format(*found.groups())
    return ""


def wanted_words(query: str) -> tuple[list[str], list[str]]:
    """Words that must be there, and words after a minus that must not."""
    try:
        words = shlex.split(query.lower().replace("\\", "\\\\").replace("'", "\\'"))
    except ValueError:  # An open quote while the user is typing.
        words = query.lower().replace('"', " ").split()
    return (
        [word for word in words if not (word.startswith("-") and len(word) > 1)],
        [word[1:] for word in words if word.startswith("-") and len(word) > 1],
    )


def searchable(entry: Entry) -> str:
    if not entry.search:
        request = entry.request or {}
        extra = (request.get("visitor"), request.get("browser"), entry.page, entry.where)
        entry.search = " ".join([entry.text, *(part for part in extra if part)]).lower()
    return entry.search


class Search:
    def __init__(self):
        self.lock = threading.Lock()
        self.streams: dict[tuple[type, Path], Stream] = {}

    def stream(self, kind: str, path: Path) -> Stream:
        reader = KINDS[kind][0]
        return self.streams.setdefault((reader, path), reader(path))

    def run(
        self,
        folder: Path,
        sources: list[tuple[str, str, object]],
        *,
        source: str = "",
        last: float | None = None,
        start: float | None = None,
        end: float | None = None,
        query: str = "",
        levels: tuple[str, ...] = LEVELS,
        limit: int = 300,
    ) -> dict:
        """The newest matching entries, how many there are over time, and the errors in them."""
        now = time.time()
        if last:
            start, end = now - last, None
        with self.lock:
            idle = time.monotonic() - IDLE_SECONDS
            self.streams = {k: s for k, s in self.streams.items() if s.used > idle}
            yes, no = wanted_words(query)
            found: list[tuple[float, int, str, Entry]] = []
            oldest = None
            # The web server notes every request, with more details than the program does.
            served = not source and any(kind in {"requests", "visitors"} for kind, _, _ in sources)
            for kind, owner, accept in sources:
                # The connection's own messages are only of use when something is wrong with it.
                if source != kind if source else kind == "tunnel":
                    continue
                path = folder / f"{owner}.{KINDS[kind][1]}"
                for entry in self.stream(kind, path).update():
                    when = entry.time
                    if accept and not accept(entry):
                        continue
                    if served and kind == "app" and entry.request:
                        continue
                    if when is not None and (oldest is None or when < oldest):
                        oldest = when
                    if (start or end) and when is None:
                        continue
                    if (start and when < start) or (end and when > end):
                        continue
                    if yes or no:
                        text = searchable(entry)
                        if not all(word in text for word in yes) or any(w in text for w in no):
                            continue
                    found.append((when or 0, entry.number, kind, entry))
            return self.answer(found, oldest, start, end or now, levels, limit, sources)

    def answer(self, found, oldest, start, end, levels, limit, sources) -> dict:
        found.sort(key=lambda item: item[:2], reverse=True)
        counts = dict.fromkeys(LEVELS, 0)
        timed = [item[0] for item in found if item[0]]
        first = start or (min(timed) if timed else end - 60)
        step = next((s for s in STEPS if (end - first) / s <= BARS), None)
        if step is None:
            step = 86400 * (int((end - first) / 86400 / BARS) + 1)
        # Days start at midnight here, not in London.
        zone = datetime.now().astimezone().utcoffset().total_seconds()
        base = (first + zone) // step
        bars = [[0, 0, 0] for _ in range(int((end + zone) // step - base) + 1)]
        problems: dict[tuple, dict] = {}
        shown = []
        causes = self.causes(found)
        for when, number, kind, entry in found:
            counts[entry.level] += 1
            if when:
                place = int((when + zone) // step - base)
                if 0 <= place < len(bars):
                    bars[place][LEVELS.index(entry.level)] += 1
            if entry.level == "error":
                self.problem(problems, when, kind, entry, causes)
            if entry.level in levels and len(shown) < limit:
                shown.append(self.view(when, number, kind, entry))
        return {
            "entries": shown,
            "matching": sum(counts[level] for level in levels),
            "counts": counts,
            "bars": bars,
            "from": base * step - zone,
            "step": step,
            "to": end,
            "oldest": oldest,
            "problems": list(problems.values())[:20],
            "sources": list(dict.fromkeys(kind for kind, _, _ in sources)),
        }

    @staticmethod
    def view(when: float, number: int, kind: str, entry: Entry) -> dict:
        return {
            "id": f"{kind}-{when}-{number}",
            "time": when or None,
            "level": entry.level,
            "source": kind,
            "text": entry.text[:20_000],
            "brief": brief(entry.text[:20_000]) if entry.level == "error" else entry.text,
            "title": entry.title,
            "where": entry.where,
            "page": entry.page,
            "request": entry.request,
            "hint": hint(entry) if entry.level != "info" else "",
        }

    @staticmethod
    def causes(found) -> dict[int, str]:
        """Failed requests by the error that the program printed at that moment."""
        errors = [
            (when, entry)
            for when, _, kind, entry in reversed(found)
            if kind == "app" and entry.level == "error" and not entry.request and entry.where
        ]
        times = [when for when, _ in errors]
        result: dict[int, str] = {}
        for when, _, kind, entry in found:
            if kind not in {"requests", "visitors"} or entry.level != "error":
                continue
            # Nginx writes whole seconds, when the answer is ready.
            near = range(bisect_left(times, when - 2), bisect_right(times, when + 1))
            if near:
                cause = errors[min(near, key=lambda i: abs(times[i] - when - 0.5))][1]
                result[id(cause)] = result[id(entry)] = entry.title.partition("?")[0]
        return result

    @staticmethod
    def problem(problems: dict, when: float, kind: str, entry: Entry, causes: dict) -> None:
        during = causes.get(id(entry), "")
        if entry.request and during:
            return  # Its cause is listed, which says more.
        if entry.request:
            path = entry.request["path"].partition("?")[0]
            title = f"{entry.request['method']} {path} failed ({entry.request['status']})"
        else:
            title = entry.title or entry.text.split("\n")[0][:400]
        advice = hint(entry)
        if kind == "build" and advice:  # Installers say one thing in several lines.
            key = (advice, "")
        else:
            key = (title if entry.request else re.sub(r"\d+", "0", title), entry.where)
        group = problems.get(key)
        if group is None:  # Newest first, so this is the latest one.
            group = problems[key] = {
                "title": title,
                "where": entry.where,
                "page": entry.page,
                "source": kind,
                "last": when or None,
                "text": entry.text[:20_000],
                "brief": brief(entry.text[:20_000]),
                "hint": advice,
                "requests": [],
                "count": 0,
            }
        if kind != "build" or title == group["title"]:
            group["count"] += 1
        if during and during not in group["requests"] and len(group["requests"]) < 3:
            group["requests"].append(during)
