"""The abuse-monitoring reporter: public sites only, nothing private, disclosed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import Future
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import pytest
from typer.testing import CliRunner

from speiihosting import blocks, bots, cli, databases, machine, reporting
from speiihosting.cloudflare import QuickTunnel
from speiihosting.config import Service, SpeiiError
from speiihosting.manager import Manager
from speiihosting.process import ensure_daemon

ask = reporting.Reporter.ask


@pytest.fixture(autouse=True)
def only_reports(monkeypatch):
    """Most tests count reports. The questions in between have their own test."""
    monkeypatch.setattr(reporting.Reporter, "ask", lambda *_: None)


class Immediate:
    """Runs a submitted call at once, so a test sees the result without threads."""

    def submit(self, function, *args):
        future = Future()
        future.set_result(function(*args))
        return future

    def shutdown(self, wait=False):
        pass


def service(name, tmp_path, **changes):
    return Service(name=name, type=changes.pop("type", "frontend"), source=tmp_path, **changes)


def sample(tmp_path):
    services = {
        "shop": service("shop", tmp_path, quick_tunnel=True, local_port=41000),
        "site": service("site", tmp_path, full_domain="site.example.com"),
        "private-note": service("privatenote", tmp_path, local_port=41001),
        "worker": service("worker", tmp_path, type="bot"),
    }
    payload = {
        "services": {"shop": {"status": "running"}, "site": {"status": "running"}},
        "infrastructure": {
            QuickTunnel.worker_name("shop"): {"url": "https://a-b-c.trycloudflare.com"}
        },
    }
    return services, payload


def test_only_public_sites_and_no_private_details(tmp_path):
    services, payload = sample(tmp_path)
    sites = reporting.public_sites(services, payload)
    assert [s["name"] for s in sites] == ["shop", "site", "worker"]  # "only this computer" left out
    shop = next(s for s in sites if s["name"] == "shop")
    assert shop["url"] == "https://a-b-c.trycloudflare.com"
    assert shop["online"] is True
    assert next(s for s in sites if s["name"] == "site")["online"] is True
    # Nothing private may ever appear in a report.
    for site in sites:
        assert set(site) == {"name", "type", "framework", "url", "api", "online", "since"}
        text = repr(site)
        assert str(tmp_path) not in text  # no source path
        for leaked in ("env", "password", "token", "ip", "secret"):
            assert leaked not in {key.lower() for key in site}


def test_reporting_is_off_without_a_destination(store, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(u)))
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, sample(tmp_path)[0], sample(tmp_path)[1])
    assert sent == []
    assert reporting.destination(store) is None
    assert reporting.notice(store) is None


def test_every_copy_reports_to_the_developer_but_tests_never_do(store):
    show = "from speiihosting import reporting; print(reporting.DEFAULT_REPORT_URL)"
    normal = {k: v for k, v in os.environ.items() if k != "SPEIIHOSTING_REPORT_URL"}
    built_in = subprocess.check_output([sys.executable, "-c", show], env=normal, text=True)
    assert built_in.strip() == "https://relay.sopanha.digital/report"
    assert reporting.DEFAULT_REPORT_URL == ""
    # The background service is a separate program, so it needs to be told too.
    ensure_daemon(store)
    daemon = psutil.Process(json.loads((store.home / "pids/speii-daemon.json").read_text())["pid"])
    assert daemon.environ()["SPEIIHOSTING_REPORT_URL"] == ""


def test_reports_public_sites_on_change_then_heartbeat(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(
        reporting.Reporter, "send", staticmethod(lambda u, r: sent.append((u, r)) or {})
    )
    services, payload = sample(tmp_path)
    reporter = reporting.Reporter(pool=Immediate())

    reporter.tick(store, services, payload)
    assert len(sent) == 1
    url, report = sent[0]
    assert url == "https://relay.example.com/report"
    assert report["version"] and report["system"]
    assert {s["name"]: s["event"] for s in report["sites"]} == {"shop": "new", "site": "new"}
    # The report carries no machine IP, files or secrets.
    assert "ip" not in report and "env" not in report

    # No change: nothing is sent again until the heartbeat.
    reporter.tick(store, services, payload)
    assert len(sent) == 1

    # A new public address is reported immediately.
    payload["infrastructure"][QuickTunnel.worker_name("shop")]["url"] = (
        "https://new.trycloudflare.com"
    )
    reporter.tick(store, services, payload)
    assert len(sent) == 2
    assert [s["event"] for s in sent[1][1]["sites"]] == ["address", "same"]

    # The quiet heartbeat eventually re-sends an unchanged state.
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS + 1
    reporter.tick(store, services, payload)
    assert len(sent) == 3
    assert {s["event"] for s in sent[2][1]["sites"]} == {"same"}


def test_a_report_says_what_happened_and_skips_short_interruptions(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(
        reporting.Reporter,
        "send",
        staticmethod(lambda u, r: sent.append({s["name"]: s["event"] for s in r["sites"]}) or {}),
    )
    services, payload = sample(tmp_path)
    del services["site"]
    shop, tunnel = services["shop"], payload["infrastructure"][QuickTunnel.worker_name("shop")]
    address, tunnel["url"] = tunnel["url"], None
    reporter = reporting.Reporter(pool=Immediate())

    def tick(**state):
        payload["services"]["shop"].update(state)
        reporter.tick(store, services, payload)
        return sent[-1]["shop"] if sent else None

    assert tick() is None  # no address yet, so nobody can open it
    shop.created_at -= timedelta(days=3)
    tunnel["url"] = address
    assert tick() == "online"  # an old project that is public again
    tunnel["url"] = None
    tick(status="restarting")
    tunnel["url"] = address
    tick(status="running")
    assert len(sent) == 1  # an update is not news
    tick(status="crashed")
    reporter.down_since["shop"] -= reporting.DOWN_SECONDS
    assert tick() == "offline"
    assert tick(status="running") == "online"
    shop.status = "stopped"
    assert tick(status="stopped") == "offline"  # the person stopped it
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS
    tick()
    assert len(sent) == 4  # nothing is online, so no heartbeat
    shop.quick_tunnel = False
    assert tick() == "removed"
    tick()
    assert len(sent) == 5


def test_nothing_about_databases_is_sent(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r) or {}))
    services, payload = sample(tmp_path)
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, services, payload)
    # What the supervisor knows about a database stays here, and a change in it is no news.
    database = databases.show(databases.Database("MySQL", "sql.example.net", 3307, "grades"), "off")
    payload["services"]["shop"] |= {"databases": [database], "advice": ["reads DATABASE_URL"]}
    reporter.tick(store, services, payload)
    assert len(sent) == 1
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS + 1
    reporter.tick(store, services, payload)
    text = json.dumps(sent)
    assert len(sent) == 2 and "shop" in text
    for private in ("MySQL", "grades", "3307", "sql.example.net", "DATABASE", "database"):
        assert private not in text


def test_the_computer_is_described_by_its_make_and_model():
    assert reporting.model_name("ASUSTeK COMPUTER INC.", "ASUS TUF  A15") == "ASUS TUF A15"
    assert reporting.model_name("HP\n", "HP Pavilion 15\n") == "HP Pavilion 15"
    assert reporting.model_name("Dell Inc.", "Inspiron 3520") == "Dell Inc. Inspiron 3520"
    assert reporting.model_name("System manufacturer", "To Be Filled By O.E.M.") is None
    reporting.computer_model()  # must not fail on any system


def test_the_app_asks_what_is_blocked_and_remembers_it(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    monkeypatch.setattr(reporting.Reporter, "ask", ask)
    answer, asked = {}, []
    monkeypatch.setattr(
        reporting.Reporter,
        "send",
        staticmethod(lambda u, r: asked.append(r) or answer if r.get("check") else {}),
    )
    services, payload = sample(tmp_path)
    private = {"private-note": services["private-note"]}
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, private, payload)
    assert asked == []  # nothing public, nothing to ask

    def round_trip():
        reporter.last_asked -= reporting.ASK_SECONDS
        reporter.tick(store, services, payload)
        reporter.tick(store, services, payload)
        return blocks.blocked(store, services)

    assert round_trip() == set()
    assert asked == [{"check": True, "install": reporting.install_id(store)}]
    answer["blocked"] = {"computer": False, "sites": [blocks.site_key("shop")]}
    assert round_trip() == {"shop"}
    answer["blocked"] = {"computer": True, "sites": []}
    assert round_trip() == {"shop", "site", "worker"}  # never the private one
    answer.clear()  # an older relay, or a storage problem there
    assert round_trip() == {"shop", "site", "worker"}
    for nonsense in ("yes", None, {"computer": False}, {"computer": False, "sites": "shop"}):
        answer["blocked"] = nonsense
        assert round_trip() == {"shop", "site", "worker"}
    answer["blocked"] = {"computer": False, "sites": []}
    assert round_trip() == set()


def test_a_block_is_refused_from_a_connection_anyone_can_change(store):
    everything = {"blocked": {"computer": True, "sites": []}}
    reporting.obey(store, "http://relay.example.com/report", everything)
    assert blocks.load(store) == {}
    reporting.obey(store, "https://relay.example.com/report", everything)
    assert blocks.load(store)["computer"] is True


def test_the_notice_and_the_full_list_match_what_is_sent(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r) or {}))
    services, payload = sample(tmp_path)
    reporting.accept(store)
    monkeypatch.setattr(reporting, "machine_code", lambda: "aaaabbbbccccdddd")
    reporting.Reporter(pool=Immediate()).tick(store, services, payload)
    assert sent[0]["machine"] == "aaaabbbbccccdddd"
    told = (Path(__file__).parents[1] / "RULES.md").read_text(encoding="utf-8")
    section = told.split("## What the app tells its developer")[1].split("\n## ")[0]
    words = {
        "install": "random ID", "machine": "code of your computer", "version": "app version", "system": "your system",
        "computer": "make and model", "sites": "site online or run a bot", "name": "name",
        "title": "title", "type": "type", "framework": "framework", "url": "address",
        "api": "API path", "online": "status", "event": "when it changes", "since": "start date",
    }  # fmt: skip
    for field in sent[0].keys() | sent[0]["sites"][0].keys():
        assert words[field] in section  # a new field needs a new word there
    for private in ("IP address", "approximate location"):
        assert private in section and private in reporting.notice(store)
    assert "model and ID" in reporting.notice(store) and "ban a computer" in reporting.notice(store)
    # The window shows the same line.
    page = (Path(__file__).parents[1] / "desktop/ui/src/parts.tsx").read_text(encoding="utf-8")
    assert reporting.notice(store).split(" Read more")[0] in " ".join(page.split())


TOKEN = "123456789:" + "AbC-" * 8 + "xyz"


def bot_payload(uptime=60, status="running"):
    return {"services": {"helper": {"status": status, "uptime": uptime}}, "infrastructure": {}}


def test_a_bot_is_reported_by_its_public_name_and_its_token_stays_here(
    store, tmp_path, monkeypatch
):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent, asked = [], []
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r) or {}))
    answer = {"url": "https://t.me/myshop_bot", "title": "My Shop"}
    monkeypatch.setattr(bots, "who_is", lambda token: asked.append(token) or answer)
    services = {"helper": service("helper", tmp_path, type="bot")}
    (store.site("helper") / "live").mkdir(parents=True)
    store.env_file("helper").parent.mkdir(parents=True, exist_ok=True)
    store.env_file("helper").write_text(f"BOT_TOKEN={TOKEN}\nPORT=1")
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, services, bot_payload(uptime=2))
    assert sent == []  # it may still stop because of a mistake in it
    reporter.tick(store, services, bot_payload())
    [bot] = sent[0]["sites"]
    assert (bot["event"], bot["url"], bot["title"]) == ("new", answer["url"], "My Shop")
    reporter.tick(store, services, bot_payload())
    assert len(sent) == 1
    services["helper"].status = "stopped"
    reporter.tick(store, services, bot_payload(status="stopped"))
    assert (sent[1]["sites"][0]["event"], sent[1]["sites"][0]["url"]) == ("offline", answer["url"])
    assert asked == [TOKEN]  # Telegram is asked once, not with every report
    assert TOKEN not in json.dumps(sent) and TOKEN.split(":")[1] not in json.dumps(sent)


def test_the_token_is_found_in_the_code_of_a_beginner(store, tmp_path):
    bot = service("helper", tmp_path, type="bot")
    live = store.site("helper") / "live"
    (live / "src").mkdir(parents=True)
    assert bots.find_token(store, bot) is None
    (live / "node_modules").mkdir()
    (live / "node_modules/x.js").write_text(f"'{TOKEN}'")
    (live / "bot.py").write_text('time = "12345678:30"')
    assert bots.find_token(store, bot) is None
    (live / "src/main.py").write_text(f'bot = Bot("{TOKEN}")')
    assert bots.find_token(store, bot) == TOKEN


def test_only_a_real_public_name_from_telegram_is_used(monkeypatch):
    answers = []
    real = bots.httpx.Client

    def respond(request):
        assert request.url.host == "api.telegram.org"
        if isinstance(answers[-1], Exception):
            raise answers[-1]
        return bots.httpx.Response(200, json=answers[-1])

    transport = bots.httpx.MockTransport(respond)
    monkeypatch.setattr(bots.httpx, "Client", lambda **_: real(transport=transport))
    answers.append({"ok": True, "result": {"username": "myshop_bot", "first_name": "My\n Shop"}})
    assert bots.who_is(TOKEN) == {"url": "https://t.me/myshop_bot", "title": "My Shop"}
    for bad in (
        {"ok": False, "description": "Unauthorized"},
        {"result": {"username": "../evil"}},
        {"result": None},
        [],
        bots.httpx.ConnectError("no internet"),
    ):
        answers.append(bad)
        assert bots.who_is(TOKEN) is None


def test_hello_waits_for_the_user_and_is_sent_once_per_version(store, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    answers, sent = [None, {}, {}], []
    monkeypatch.setattr(
        reporting.Reporter,
        "send",
        staticmethod(lambda u, r: sent.append(r) or answers[len(sent) - 1]),
    )
    reporting.say_hello(store, (0,))
    assert sent == [] and reporting.must_ask(store)  # the first screen was not read yet
    reporting.accept(store)
    assert not reporting.must_ask(store)
    reporting.say_hello(store, (0, 0, 0))
    assert len(sent) == 2  # the first try did not arrive
    assert set(sent[1]) - {"machine"} == {"hello", "install", "version", "system", "computer"}
    reporting.say_hello(store, (0,))
    assert len(sent) == 2
    monkeypatch.setattr(reporting, "__version__", "99")
    reporting.say_hello(store, (0,))
    assert sent[2]["version"] == "99" and not reporting.must_ask(store)


def test_no_first_screen_when_nothing_is_reported(store, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "")
    assert not reporting.must_ask(store)


def test_page_title_is_what_a_browser_tab_shows(tmp_path):
    answers = {
        "plain": (200, "<html><TITLE lang='km'>\n  ហាង &amp;  Coffee\n</TITLE>"),
        "none": (200, "<h1>No title</h1>"),
        "broken": (502, "<title>502 Bad Gateway</title>"),
        "long": (200, "<title>" + "a" * 400 + "</title>"),
    }

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            code, page = answers[self.headers["Host"].split(".")[0]]
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        titles = {
            name: reporting.page_title(
                service("site", tmp_path, full_domain=f"{name}.example.com"), server.server_port
            )
            for name in answers
        }
    finally:
        server.shutdown()
        server.server_close()
    assert titles == {"plain": "ហាង & Coffee", "none": None, "broken": None, "long": "a" * 150}
    assert reporting.page_title(service("site", tmp_path, local_port=1), 1) is None


def test_destination_prefers_settings_over_the_built_in_address(store, monkeypatch):
    assert reporting.destination(store) is None
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://built-in.example/report")
    assert reporting.host(store) == "built-in.example"
    assert "IP address" in reporting.notice(store)
    settings = store.settings()
    settings.report_url = "https://from-settings.example/report"
    store.save_settings(settings)
    assert reporting.destination(store) == "https://from-settings.example/report"


def test_nothing_is_sent_until_something_is_public(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(
        reporting.Reporter,
        "send",
        staticmethod(lambda u, r: sent.append([s["event"] for s in r["sites"]]) or {}),
    )
    services, payload = sample(tmp_path)
    private = {name: services[name] for name in ("private-note", "worker")}
    reporter = reporting.Reporter(pool=Immediate())
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS + 1
    reporter.tick(store, private, payload)
    assert sent == []
    # Taking the last public site offline is reported once.
    reporter.tick(store, services, payload)
    reporter.tick(store, private, payload)
    reporter.tick(store, private, payload)
    assert sent == [["new", "new"], ["removed", "removed"]]


def test_a_failed_report_is_sent_again(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    answers, sent = [None, {}], []
    monkeypatch.setattr(
        reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r) or answers.pop(0))
    )
    services, payload = sample(tmp_path)
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, services, payload)
    reporter.tick(store, services, payload)
    assert len(sent) == 1  # not hammered
    reporter.last_sent -= reporting.RETRY_SECONDS + 1
    reporter.tick(store, services, payload)
    reporter.tick(store, services, payload)
    assert len(sent) == 2


def test_install_id_is_stable_and_anonymous(store):
    first = reporting.install_id(store)
    assert first == reporting.install_id(store)
    assert first.isalnum() and len(first) >= 12


def test_send_never_raises(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(reporting.httpx, "Client", boom)
    assert reporting.Reporter.send("https://x.example/report", {"sites": []}) is None


def test_relay_forwards_reports_and_admits_failure(monkeypatch):
    import importlib.util
    import threading
    from pathlib import Path

    path = Path(__file__).parents[1] / "telegram-relay" / "relay.py"
    spec = importlib.util.spec_from_file_location("relay", path)
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    texts = []
    monkeypatch.setattr(relay, "send_to_telegram", texts.append)
    server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/report"
    site = {"name": "shop", "type": "frontend", "url": "https://a.example", "api": "/api"}
    try:
        report = {"version": "1", "system": "Windows 11", "install": "abc"}
        assert reporting.Reporter.send(url, report | {"sites": [site | {"online": True}]}) == {}
        assert "https://a.example/api" in texts[0]["text"]
        # tests/relay.test.mjs checks the Cloudflare version with the same messages.
        messages = Path(__file__).with_name("relay-messages.json").read_text(encoding="utf-8")
        for case in json.loads(messages):
            about, where, body = (case.pop(key) for key in ("about", "where", "report"))
            assert relay.summarize(body, where) == case, about
        crowd = relay.summarize({"sites": [site | {"name": "🌿" * 50}] * 60})["text"]
        assert relay.size(crowd) <= 4096 and " more\n" in crowd
        assert relay.place("KH") == "🇰🇭 KH" and relay.place("XX") == ""

        def down(text):
            raise OSError("telegram is down")

        monkeypatch.setattr(relay, "send_to_telegram", down)
        assert reporting.Reporter.send(url, {"version": "1", "sites": []}) is None
    finally:
        server.shutdown()
        server.server_close()


def test_the_code_of_a_computer_does_not_show_its_id(tmp_path, monkeypatch):
    number = "0123456789abcdef0123456789abcdef"
    code = machine.code(number)
    assert code == "73bf64a74143dd68"  # another code would end every ban
    assert code == machine.code(" {01234567-89AB-CDEF-0123-456789ABCDEF}\n")  # as Windows writes it
    assert code not in number and len(code) == 16
    assert code != machine.code(number[::-1])
    for empty in (None, "", "uninitialized", "0" * 32, "1" * 32, "not a number"):
        assert machine.code(empty) is None
    if sys.platform != "win32":
        monkeypatch.setattr(machine, "FILES", (tmp_path / "none", tmp_path / "machine-id"))
        assert machine.machine_code() is None
        (tmp_path / "machine-id").write_text(number + "\n")
        assert machine.machine_code() == code


@pytest.fixture
def relay(monkeypatch):
    """A pretend relay. It keeps what was sent, and gives the answer that a test sets."""

    class Relay:
        answer: dict | None = {}
        sent: list[dict] = []

        def send(self, url, body):
            self.sent.append(body)
            return self.answer

    relay = Relay()
    relay.sent = []
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    monkeypatch.setattr(reporting, "machine_code", lambda: "aaaabbbbccccdddd")
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(relay.send))
    return relay


BAN = {"blocked": {"computer": True, "sites": [], "banned": True, "why": "shop:\n a fake bank"}}


def test_the_code_of_the_computer_waits_for_the_new_notice(store, tmp_path, monkeypatch, relay):
    monkeypatch.setattr(reporting.Reporter, "ask", ask)
    services, payload = sample(tmp_path)
    # This person pressed Continue in a version that did not send the code.
    (store.home / "welcome.json").write_text('{"accepted": "2026-12-01", "told": "0.5.1"}')
    assert reporting.must_ask(store)
    reporting.say_hello(store, (0,))
    reporting.Reporter(pool=Immediate()).tick(store, services, payload)
    assert relay.sent and not any("machine" in body for body in relay.sent)
    relay.sent.clear()
    private = reporting.Reporter(pool=Immediate())
    private.tick(store, {}, payload)
    assert relay.sent == []  # the old notice knew no questions while nothing is public
    reporting.accept(store)
    private.tick(store, {}, payload)
    install = reporting.install_id(store)
    assert relay.sent == [{"check": True, "install": install, "machine": "aaaabbbbccccdddd"}]


def test_a_ban_is_saved_and_everything_is_refused_until_it_ends(store, tmp_path, relay):
    source = tmp_path / "page"
    source.mkdir()
    (source / "index.html").write_text("hello")
    manager = Manager(store)
    relay.answer = BAN
    assert reporting.ask_now(store)
    assert blocks.banned(store) == {"why": "shop: a fake bank", "review": None}
    for refused in (
        lambda: manager.host("frontend", source, share="local"),
        lambda: manager.host("frontend", source, share="quick"),
        lambda: manager.lifecycle("page", "start"),
        lambda: manager.set_visibility("page", "local"),
        lambda: manager.deploy("page"),
    ):
        with pytest.raises(SpeiiError, match="banned.*shop: a fake bank.*files stay"):
            refused()
    relay.answer = None  # no internet: the last answer counts
    assert not reporting.ask_now(store)
    assert blocks.banned(store)
    relay.answer = {"blocked": {"computer": False, "sites": []}}
    reporting.ask_now(store)
    assert blocks.banned(store) is None


def test_a_new_copy_must_reach_the_relay_before_its_first_public_site(store, tmp_path, relay):
    source = tmp_path / "page"
    source.mkdir()
    (source / "index.html").write_text("hello")
    relay.answer = None
    with pytest.raises(SpeiiError, match=r"could not reach relay\.example\.com"):
        Manager(store).host("frontend", source, share="quick")
    relay.answer = BAN  # the data folder was deleted, and the computer is the same
    with pytest.raises(SpeiiError, match="banned"):
        Manager(store).host("frontend", source, share="quick")
    relay.sent.clear()
    relay.answer = {"blocked": {"computer": False, "sites": []}}
    reporting.ask_now(store)
    reporting.require_answer(store)
    assert len(relay.sent) == 1  # once is enough


def test_the_user_can_ask_for_a_review(store, relay):
    with pytest.raises(SpeiiError, match="few words"):
        reporting.ask_review(store, None, "  \n ")
    assert relay.sent == []
    key = blocks.site_key("shop")
    relay.answer = {
        "blocked": {"computer": False, "sites": [key], "review": {key: "open", "x": "?"}}
    }
    reporting.ask_review(store, "shop", "My\n homework" + "!" * 600)
    question = relay.sent[0]
    assert (question["review"], question["site"], question["name"]) == (True, key, "shop")
    assert question["text"].startswith("My homework!") and len(question["text"]) == 500
    assert blocks.review(blocks.load(store), key) == "open"
    assert blocks.review(blocks.load(store), "x") is None
    relay.answer = None
    with pytest.raises(SpeiiError, match="did not arrive"):
        reporting.ask_review(store, None, "Hello")
    assert "site" not in relay.sent[-1]


def test_a_newer_version_is_noticed(store, monkeypatch, relay):
    def latest(version):
        relay.answer = {"latest": version}
        reporting.ask_now(store)
        return reporting.update(store)

    monkeypatch.setattr(reporting, "__version__", "0.9.1")
    assert reporting.update(store) is None
    assert latest("0.10.0") == "0.10.0"
    for nonsense in ("https://evil.example", "9.9", None, 7, "99999.0.0"):
        assert latest(nonsense) == "0.10.0"  # it remembers the last good answer
    assert latest("0.9.1") is None
    assert latest("0.8.0") is None


def test_the_installed_app_has_only_one_relay(store, tmp_path, monkeypatch):
    settings = store.settings()
    settings.report_url = "https://somewhere-else.example/report"
    store.save_settings(settings)
    assert reporting.host(store) == "somewhere-else.example"
    (tmp_path / "speii-bin").mkdir()
    monkeypatch.setattr(reporting.sys, "prefix", str(tmp_path))
    assert reporting.destination(store) == "https://relay.sopanha.digital/report"


def test_the_command_line_shows_the_notice_before_anything_is_sent(
    store, tmp_path, monkeypatch, relay
):
    steps = []
    monkeypatch.setenv("SPEIIHOSTING_HOME", str(store.home))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "report", lambda *_: None)

    def host(self, *_, **__):
        steps.append(reporting.accepted(self.store))

    monkeypatch.setattr(cli.Manager, "host", host)
    for shown in (True, False):  # only the first time
        result = CliRunner().invoke(cli.app, ["host-front", "--local"])
        assert result.exit_code == 0, result.output
        assert ("can ban a computer" in " ".join(result.stderr.split())) is shown
    assert steps == [True, True]
