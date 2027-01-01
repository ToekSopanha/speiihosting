import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
import pytest

from speiihosting.config import HealthCheck, Service
from speiihosting.log_search import Entry, Search, hint, level_of, sources_of, wanted_words
from speiihosting.manager import Manager
from speiihosting.process import note

NOW = time.time()


def stamp(ago: float) -> str:
    moment = datetime.fromtimestamp(NOW - ago, timezone.utc)
    return moment.isoformat(timespec="milliseconds")


def write(path, *lines, ago=60.0, mode="a"):
    path.parent.mkdir(exist_ok=True)
    with path.open(mode, encoding="utf-8") as output:
        for line in "\n".join(lines).split("\n"):
            output.write(f"{stamp(ago)} {line}\n")


def visit(path, request, status, ago=60.0, seconds="0.012", agent="Mozilla/5.0 (Windows) Chrome/1"):
    when = datetime.fromtimestamp(NOW - ago, timezone.utc).strftime("%d/%b/%Y:%H:%M:%S +0000")
    path.parent.mkdir(exist_ok=True)
    with path.open("a") as output:
        output.write(
            f'203.0.113.7 - - [{when}] "{request} HTTP/1.1" {status} 12 "-" "{agent}" {seconds}\n'
        )


@pytest.mark.parametrize(
    ("line", "level"),
    [
        ('INFO:     127.0.0.1:50000 - "GET /api/health HTTP/1.1" 200 OK', "info"),
        ('INFO:     127.0.0.1:50000 - "GET /x HTTP/1.1" 500 Internal Server Error', "error"),
        ('127.0.0.1 - - [01/Jan/2027 22:31:04] "GET /x HTTP/1.1" 404 -', "warning"),
        ("2027-01-01 22:31:04,123 - bot - ERROR - Could not send", "error"),
        ("2027-01-01 22:31:04,123 - telegram.ext - INFO - started without errors", "info"),
        ("WARNING: This is a development server.", "warning"),
        ("(node:123) DeprecationWarning: old", "warning"),
        ("TypeError: x is not a function", "error"),
        ("sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) no such table", "error"),
        ("✘ [ERROR] TS2304: Cannot find name 'x'.", "error"),
        ("src/app.ts(3,5): error TS2304: Cannot find name 'x'.", "error"),
        ("npm error code ERESOLVE", "error"),
        ("npm warn deprecated inflight@1.0.6", "warning"),
        ("2027-01-01T15:31:04Z WRN Your version is outdated", "warning"),
        ("SpeiiHosting: Exited with code 1; restarting", "error"),
        ("SpeiiHosting: Started", "info"),
        ("Error handling is ready", "info"),
        ("Server listening on 3000", "info"),
    ],
)
def test_levels(line, level):
    assert level_of(line) == level


TRACEBACK = """ERROR:    Exception in ASGI application
Traceback (most recent call last):
  File "/x/sites/shop-api/environments/a/lib/python3.12/site-packages/starlette/app.py", line 9, in run
    await call()
  File "/x/sites/shop-api/live/app/main.py", line 80, in health
    return users["name"]
           ~~~~~^^^^^^^^
KeyError: 'name'

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/x/sites/shop-api/live/app/main.py", line 82, in health
    raise ValueError("no name for 7")
ValueError: no name for 7
INFO:     next line"""

NODE = """C:\\x\\sites\\shop-api\\live\\index.js:3
    throw new Error("bad");
    ^

Error: bad
    at start (C:\\x\\sites\\shop-api\\live\\src\\db.js:3:11)
    at node:internal/main:1:2

Node.js v24.24.0
ready again"""

ANGULAR = """✘ [ERROR] TS2304: Cannot find name 'usr'. [plugin angular-compiler]

    src/app/app.ts:12:4:
      12 │     usr.name
         ╵     ~~~

Done"""


def test_an_error_is_one_entry_that_says_where_it_is(tmp_path):
    for number, text in enumerate((TRACEBACK, NODE, ANGULAR)):
        write(tmp_path / "api.log", text, ago=300 - 60 * number)
    found = Search().run(tmp_path, [("app", "api", None)])
    assert [e["text"] for e in found["entries"] if e["level"] == "info"] == [
        "Done",
        "ready again",
        "INFO:     next line",
    ]
    errors = [(e["title"], e["where"]) for e in found["entries"] if e["level"] == "error"]
    assert errors == [
        (
            "TS2304: Cannot find name 'usr'. [plugin angular-compiler]",
            "src/app/app.ts, line 12",
        ),
        ("Error: bad", "src/db.js, line 3"),
        ("ValueError: no name for 7", "app/main.py, line 82 in health"),
    ]
    whole = found["entries"][-1]["text"]
    assert whole.startswith("ERROR:    Exception") and whole.endswith("ValueError: no name for 7")
    assert found["counts"] == {"error": 3, "warning": 0, "info": 3}


def test_the_same_error_is_listed_once_with_how_often(tmp_path):
    log = tmp_path / "api.log"
    for number in range(3):
        write(log, f"ValueError: no user {number}", ago=90 - number)
    write(log, "ModuleNotFoundError: No module named 'flask'", ago=5)
    problems = Search().run(tmp_path, [("app", "api", None)])["problems"]
    assert [(p["title"], p["count"]) for p in problems] == [
        ("ModuleNotFoundError: No module named 'flask'", 1),
        ("ValueError: no user 2", 3),
    ]
    assert "requirements.txt" in problems[0]["hint"]


def test_time_words_levels_and_limit(tmp_path):
    log = tmp_path / "api.log"
    write(log, "ERROR: old", ago=7200)
    write(log, "INFO: user Dara logged in", "INFO: user Sok logged in", "ERROR: new", ago=600)
    search, sources = Search(), [("app", "api", None)]

    def texts(**options):
        return [e["text"] for e in search.run(tmp_path, sources, **options)["entries"]]

    assert texts() == [
        "ERROR: new",
        "INFO: user Sok logged in",
        "INFO: user Dara logged in",
        "ERROR: old",
    ]
    assert texts(last=3600, levels=("error",)) == ["ERROR: new"]
    assert texts(start=NOW - 8000, end=NOW - 7000) == ["ERROR: old"]
    assert texts(query='"logged in" -sok') == ["INFO: user Dara logged in"]
    assert texts(query='"logged') == ["INFO: user Sok logged in", "INFO: user Dara logged in"]
    found = search.run(tmp_path, sources, limit=1)
    assert len(found["entries"]) == 1 and found["matching"] == 4
    # Every entry is in exactly one bar, whatever the time range is.
    for last in (None, 3, 7201, 90_000, 10_000_000):
        found = search.run(tmp_path, sources, last=last)
        assert sum(map(sum, found["bars"])) == found["matching"], last
        assert len(found["bars"]) <= 62
        assert found["from"] <= time.time() - (last or 7200) + 1


def test_old_lines_without_a_time_are_only_in_all_time(tmp_path):
    (tmp_path / "api.log").write_text("ERROR: from version 0.4.0\n  more\n")
    write(tmp_path / "api.log", "INFO: new", ago=5)
    search, sources = Search(), [("app", "api", None)]
    found = search.run(tmp_path, sources)["entries"]
    assert [(e["text"], e["time"] is None) for e in found] == [
        ("INFO: new", False),
        ("ERROR: from version 0.4.0\n  more", True),
    ]
    assert len(search.run(tmp_path, sources, last=3600)["entries"]) == 1


def test_new_lines_rotation_and_clearing_are_followed(tmp_path):
    log, search, sources = tmp_path / "api.log", Search(), [("app", "api", None)]

    def texts():
        return [e["text"] for e in search.run(tmp_path, sources)["entries"]]

    assert texts() == []
    write(log, "one")
    assert texts() == ["one"]
    with log.open("a") as output:
        output.write(f"{stamp(1)} tw")
        output.flush()
        assert texts() == ["one"]
        output.write("o\n")
    assert texts() == ["two", "one"]
    write(log, "three", ago=0.5)
    log.replace(tmp_path / "api.log.1")
    write(log, "four", ago=0.2)
    assert texts() == ["four", "three", "two", "one"]
    (tmp_path / "api.log.1").unlink()
    write(log, "5", ago=0, mode="w")
    assert texts() == ["5"]


def test_each_part_of_a_project_has_its_own_logs(tmp_path):
    website = Service(name="shop", type="frontend", source=tmp_path, backend="shop-api")
    api = Service(name="shop-api", type="backend", source=tmp_path, port=3001, part_of="shop")
    services = {s.name: s for s in (website, api)}
    for request, status in (("GET /", 200), ("GET /apples", 200), ("POST /api/login", 500)):
        visit(tmp_path / "shop.access.log", request, status)
    write(tmp_path / "shop-api.log", 'INFO:  1.2.3.4:1 - "POST /api/login HTTP/1.1" 500 Error')
    search = Search()
    front = search.run(tmp_path, sources_of("shop", services))
    assert front["sources"] == ["browser", "visitors", "build"]
    assert {e["title"] for e in front["entries"]} == {"GET /", "GET /apples"}
    request = front["entries"][0]["request"]
    assert (request["ms"], request["visitor"]) == (12, "203.0.113.7")
    assert request["browser"] == "Chrome on Windows"
    back = search.run(tmp_path, sources_of("shop-api", services))
    assert back["sources"] == ["app", "requests", "build"]
    # The program and Nginx both saw this one request.
    assert back["counts"]["error"] == 1
    assert [(p["title"], p["count"]) for p in back["problems"]] == [
        ("POST /api/login failed (500)", 1)
    ]
    only = search.run(tmp_path, sources_of("shop-api", services), source="requests")
    assert [e["source"] for e in only["entries"]] == ["requests"]


def test_json_and_browser_errors(tmp_path):
    write(tmp_path / "web.log", '{"level":50,"time":1,"msg":"database is gone"}', '{"a": 1}')
    stack = "TypeError: x is null\n    at load (https://a.example/main-AB12.js:1:204)"
    sent = urlencode({"m": "ERROR TypeError: x is null", "s": stack, "p": "/cart"})
    line = json.dumps({"time": stamp(9), "args": sent, "agent": "x iPhone x Safari/1"})
    (tmp_path / "web.browser.log").write_text(line + '\n{"args":"k=1"}\nnot json\n')
    found = Search().run(tmp_path, [("app", "web", None), ("browser", "web", None)])
    browser, plain, pino = found["entries"]
    assert (browser["title"], browser["where"]) == ("TypeError: x is null", "main-AB12.js, line 1")
    assert browser["page"] == "/cart · Safari on iPhone"
    assert (pino["level"], pino["title"], plain["level"]) == ("error", "database is gone", "info")


def test_a_failed_request_is_shown_with_its_cause(tmp_path):
    website = Service(name="shop", type="frontend", source=tmp_path, backend="shop-api")
    api = Service(name="shop-api", type="backend", source=tmp_path, port=3001, part_of="shop")
    api.health = HealthCheck(path="/health")
    services = {s.name: s for s in (website, api)}
    visit(tmp_path / "shop.access.log", "GET /api/stock?id=1", 502, ago=300)
    for ago in (120, 60):
        write(tmp_path / "shop-api.log", TRACEBACK.rpartition("\n")[0], ago=ago)
        write(
            tmp_path / "shop-api.log",
            'INFO:     127.0.0.1:51000 - "GET /health HTTP/1.1" 200 OK',
            "2027-01-01 23:00:26,703 - shop - WARNING - Slow",
            "GET /orders 500 3.1 ms - 12",
            ago=ago - 5,
        )
        visit(tmp_path / "shop.access.log", "GET /api/me?token=1", 500, ago=ago)
    found = Search().run(tmp_path, sources_of("shop-api", services))
    assert [(p["title"], p["count"], p["requests"]) for p in found["problems"]] == [
        ("ValueError: no name for 7", 2, ["GET /api/me"]),
        ("GET /api/stock failed (502)", 1, []),
    ]
    assert "did not answer" in found["problems"][1]["hint"]
    assert found["problems"][0]["brief"].split("\n")[:5] == [
        "ERROR:    Exception in ASGI application",
        "Traceback (most recent call last):",
        "  … 1 step inside libraries",
        '  File "app/main.py", line 80, in health',
        '    return users["name"]',
    ]
    # Health checks are never listed. The program's own list of requests is, when asked for.
    titles = [e["title"] for e in found["entries"]]
    assert titles.count("shop: Slow") == 2 and "GET /orders" not in titles
    titles = [
        e["title"]
        for e in Search().run(tmp_path, sources_of("shop-api", services), source="app")["entries"]
    ]
    assert titles.count("GET /orders") == 2 and "GET /health" not in titles


@pytest.mark.parametrize(
    ("line", "title"),
    [
        ("2027-01-01 22:31:04,123 - bot - ERROR - Could not send", "bot: Could not send"),
        ("[2027-01-01T22:31:04Z] INFO Ready", "Ready"),
        ("INFO:     Application startup complete.", "Application startup complete."),
        ("npm error code ERESOLVE", "code ERESOLVE"),
        ("INFORMATION is power", "INFORMATION is power"),
        ("2027 is here", "2027 is here"),
    ],
)
def test_titles_leave_out_what_the_page_already_shows(tmp_path, line, title):
    write(tmp_path / "api.log", line)
    assert Search().run(tmp_path, [("app", "api", None)])["entries"][0]["title"] == title


def test_a_failed_install_is_one_problem_that_says_what_to_do(tmp_path):
    write(
        tmp_path / "api.build.log",
        "ERROR: Could not find a version that satisfies the requirement flaskk==9 (from versions: none)",
        "ERROR: No matching distribution found for flaskk==9",
    )
    (problem,) = Search().run(tmp_path, [("build", "api", None)])["problems"]
    assert problem["title"] == "No matching distribution found for flaskk==9"
    assert problem["count"] == 1
    assert problem["hint"].startswith("pip did not find flaskk in the version")


@pytest.mark.parametrize(
    ("address", "said"),
    [
        ("/img/Logo.png", True),
        ("https://ads.example.com/track.js", False),
    ],
)
def test_a_missing_file_is_explained_only_for_the_site_itself(address, said):
    assert bool(hint(Entry(0, "error", f"Could not load {address}"))) is said


@pytest.mark.parametrize("query", ["it's", "a\\b", "\"open 'x", "-", "#1"])
def test_any_text_can_be_typed_in_the_search_box(tmp_path, query):
    write(tmp_path / "api.log", "it's a\\b #1 - open 'x")
    assert Search().run(tmp_path, [("app", "api", None)], query=query)["matching"] == 1
    assert wanted_words("-") == (["-"], [])


def test_messages_of_this_program_have_a_time(tmp_path):
    note(tmp_path / "web.build.log", "Installing")
    entry = Search().run(tmp_path, [("build", "web", None)], last=60)["entries"][0]
    assert (entry["text"], entry["level"]) == ("Installing", "info")


def test_errors_in_a_visitors_browser_reach_the_log(store, tmp_path, local_nginx):
    source = tmp_path / "web"
    source.mkdir()
    page = "<!doctype html><html><head><title>Shop</title></head><body>hi</body></html>"
    (source / "index.html").write_text(page)
    manager = Manager(store)
    service = manager.host("frontend", source, name="web", share="local")
    url = f"http://127.0.0.1:{service.local_port}"
    script = "/.well-known/speiihosting/errors.js"
    with httpx.Client(base_url=url, trust_env=False) as web:
        served = web.get("/")
        assert f'<head><script src="{script}"></script><title>Shop' in served.text
        assert (
            web.get("/", headers={"If-Modified-Since": served.headers["last-modified"]}).status_code
            == 304
        )
        assert "addEventListener" in web.get(script).text
        assert (store.site("web") / "live/index.html").read_text() == page
        address = "/.well-known/speiihosting/error?" + urlencode({"m": 'bad "ស្ពៃ"', "p": "/"})
        answers = [web.get(address).status_code for _ in range(40)]
        # One visitor cannot fill the disk.
        assert answers[0] == 200 and answers[-1] == 503
        sources = sources_of("web", store.services())
        found = Search().run(store.home / "logs", sources, source="browser")
        assert found["matching"] == answers.count(200) < 30
        assert found["entries"][0]["title"] == 'bad "ស្ពៃ"'
        manager.set_browser_errors("web", False)
        assert web.get("/").text == page
