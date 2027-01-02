"""Publishing without a domain, using a stand-in for cloudflared."""

import json
import sys
import threading
import time
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from typer.testing import CliRunner

from speiihosting import blocks, isolation
from speiihosting.cli import app
from speiihosting.cloudflare import QuickTunnel
from speiihosting.config import Service, SpeiiError
from speiihosting.inspection import describe
from speiihosting.manager import Manager
from speiihosting.nginx import Nginx
from speiihosting.process import ensure_daemon, stop_daemon
from speiihosting.project_config import options
from speiihosting.storage import read_json


def eventually(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("Timed out")


def test_address_parsing_ignores_api_errors():
    tunnel = QuickTunnel()
    tunnel.line('ERR failed: Post "https://api.trycloudflare.com/tunnel": timeout')
    assert tunnel.state() == {"url": None, "connected": False, "ready": False, "problem": None}
    tunnel.line("INF |  https://two-words-here.trycloudflare.com   |")
    tunnel.line("INF Registered tunnel connection connIndex=0")
    assert tunnel.state() == {
        "url": "https://two-words-here.trycloudflare.com",
        "connected": True,
        "ready": False,
        "problem": None,
    }
    tunnel.reset()
    assert tunnel.state()["url"] is None


@pytest.mark.parametrize(
    "line, words",
    [
        ("quick tunnel provisioning failed with status 500", "error 500"),
        ("quick tunnel provisioning failed with status 429", "error 429"),
        (
            "ERR Error unmarshaling QuickTunnel response: error code: 1101 "
            'error="invalid character" status_code="500 Internal Server Error"',
            "error 500",
        ),
        ('failed to request quick Tunnel: Post "https://api.trycloudflare.com": EOF', "internet"),
    ],
)
def test_the_reason_for_no_address_stays_until_there_is_one(line, words):
    tunnel = QuickTunnel()
    tunnel.line(line)
    tunnel.reset()  # cloudflared ended and starts again
    assert words in tunnel.state()["problem"]
    tunnel.line("INF Requesting new quick Tunnel on trycloudflare.com...")
    assert words in tunnel.state()["problem"]
    tunnel.line("INF |  https://two-words-here.trycloudflare.com   |")
    assert tunnel.state()["problem"] is None


def test_an_error_500_from_cloudflare_is_explained(store, tmp_path, local_nginx, fake_cloudflared):
    fake_cloudflared.write_text(
        f"#!{sys.executable}\nprint('quick tunnel provisioning failed with status 500')\nexit(1)\n"
    )
    source = tmp_path / "hello"
    source.mkdir()
    (source / "index.html").write_text("hello world")
    service = Manager(store).host("frontend", source, share="quick")
    state = eventually(
        lambda: (s := describe(store, store.resolve("hello")))["address_problem"] and s
    )
    assert "error 500" in state["address_problem"] and state["url"] is None
    # The site itself is fine.
    local = f"http://127.0.0.1:{service.local_port}"
    assert httpx.get(local, trust_env=False).text == "hello world"


def test_root_cannot_host_a_site_that_would_only_answer_error_500(
    store, tmp_path, local_nginx, monkeypatch
):
    (tmp_path / "index.html").write_text("hello world")
    monkeypatch.setattr(isolation, "is_root", lambda: True)
    with pytest.raises(SpeiiError, match="normal user"):
        Manager(store).host("frontend", tmp_path, name="hello", share="local")
    assert store.services() == {}


def test_defaults_need_no_domain_and_backends_stay_private(tmp_path):
    empty = dict.fromkeys(("subdomain", "domain", "share", "port"))
    assert options(tmp_path, "frontend", empty)["share"] == "quick"
    assert options(tmp_path, "dynamic", empty)["share"] == "quick"
    assert options(tmp_path, "frontend", {**empty, "subdomain": "www"})["share"] is None
    assert options(tmp_path, "frontend", {**empty, "share": "local"})["share"] == "local"
    assert options(tmp_path, "bot", empty)["share"] is None
    assert options(tmp_path, "backend", {**empty, "port": 8000})["share"] is None
    with pytest.raises(SpeiiError, match="private"):
        options(tmp_path, "backend", {**empty, "port": 8000, "share": "quick"})


def test_site_goes_online_without_a_domain_and_changes_visibility(
    store, tmp_path, local_nginx, fake_cloudflared
):
    source = tmp_path / "hello"
    source.mkdir()
    (source / "index.html").write_text("hello world")
    manager = Manager(store)
    service = manager.host("frontend", source, share="quick")
    assert service.visibility == "quick" and not service.full_domain
    state = eventually(
        lambda: (s := describe(store, store.resolve("hello")))["stages"]["tunnel_connected"] and s
    )
    assert state["url"] == "https://calm-river-test.trycloudflare.com"
    local = f"http://127.0.0.1:{service.local_port}"
    assert state["local_url"] == local
    assert httpx.get(local, trust_env=False).text == "hello world"
    assert httpx.get(f"{local}/.well-known/speiihosting", trust_env=False).text == "hello"
    # The fake address does not exist, so it must not be reported as reachable.
    assert state["stages"]["address_ready"] is False
    # The user's personal ~/.cloudflared/config.yml must never be used.
    arguments = (store.home / "logs/hello.tunnel.log").read_text()
    assert f"--config {store.home / 'quick-tunnel.yml'}" in arguments
    assert f"--url {local}" in arguments

    manager.set_visibility("hello", "local")
    eventually(lambda: describe(store, store.resolve("hello"))["url"] is None)
    assert httpx.get(local, trust_env=False).text == "hello world"
    assert describe(store, store.resolve("hello"))["visibility"] == "local"
    manager.set_visibility("hello", "quick")
    eventually(lambda: describe(store, store.resolve("hello"))["url"])

    # Asking again replaces the tunnel, for when Cloudflare never publishes the first name.
    renewed = manager.set_visibility("hello", "quick")
    assert renewed.local_port != service.local_port
    local = f"http://127.0.0.1:{renewed.local_port}"
    log = store.home / "logs/hello.tunnel.log"
    eventually(lambda: f"--url {local}" in log.read_text())
    assert httpx.get(local, trust_env=False).text == "hello world"

    manager.lifecycle("hello", "stop")
    with pytest.raises(httpx.HTTPError):
        httpx.get(local, trust_env=False)
    manager.remove("hello")
    assert not list((store.home / "logs").glob("hello.*"))


def test_daemon_reports_public_sites_but_not_private_ones(
    store, tmp_path, local_nginx, fake_cloudflared
):
    received, senders = [], set()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            senders.add(self.headers["User-Agent"])
            if "check" not in body:
                received.append(body)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    relay = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    settings = store.settings()
    settings.report_url = f"http://127.0.0.1:{relay.server_address[1]}/report"
    store.save_settings(settings)

    manager = Manager(store)
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "index.html").write_text("only me")
    manager.host("frontend", secret, name="secret", share="local")
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "index.html").write_text("<title>Our shop</title>everyone")
    manager.host("frontend", shared, name="shared", share="quick")

    def with_address():
        for report in received:
            site = next((s for s in report["sites"] if s["name"] == "shared"), None)
            if site and site["url"]:
                return report, site
        return None

    report, site = eventually(with_address)
    names = {s["name"] for s in report["sites"]}
    assert "shared" in names and "secret" not in names  # private site never reported
    assert site["url"] == "https://calm-river-test.trycloudflare.com"
    assert (site["title"], site["event"], site["online"]) == ("Our shop", "new", True)
    assert report["version"] and report["install"]
    # Cloudflare, where a relay can run, refuses a library's default name.
    assert senders == {f"SpeiiHosting/{report['version']}"}
    # No report ever mentions the private site, its folder, or an IP address.
    for message in received:
        blob = json.dumps(message)
        assert "secret" not in blob
        assert str(tmp_path) not in blob
    relay.shutdown()


def test_a_blocked_site_goes_offline_but_still_works_on_this_computer(
    store, tmp_path, local_nginx, fake_cloudflared
):
    verdicts, events = {}, []

    class Relay(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.extend(site["event"] for site in body.get("sites", []))
            answer = json.dumps({"blocked": verdicts.get(events[-1] if events else "")}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    relay = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    settings = store.settings()
    settings.report_url = f"http://127.0.0.1:{relay.server_address[1]}/report"
    store.save_settings(settings)
    block = {"computer": False, "sites": [blocks.site_key("shop")]}
    verdicts["new"] = verdicts["blocked"] = block
    try:
        manager = Manager(store)
        source = tmp_path / "shop"
        source.mkdir()
        (source / "index.html").write_text("shop page")
        service = manager.host("frontend", source, name="shop", share="quick")
        tunnel = QuickTunnel.worker_name("shop")

        def running():
            return tunnel in read_json(store.home / "runtime.json", {}).get("infrastructure", {})

        eventually(lambda: "blocked" in events)
        assert not running()
        assert describe(store, store.resolve("shop"))["blocked"] is True
        local = f"http://127.0.0.1:{service.local_port}/"
        assert httpx.get(local, trust_env=False).text == "shop page"
        # Asking for a new free address, or updating, does not get around it.
        with pytest.raises(SpeiiError, match="turned off shop"):
            manager.set_visibility("shop", "quick")
        manager.deploy("shop")
        assert not running()
        # It is remembered when the supervisor starts again.
        stop_daemon(store)
        ensure_daemon(store)
        eventually(lambda: describe(store, store.resolve("shop"))["blocked"])
        assert not running()
        # A private version is fine, and after an unblock the address comes back.
        assert manager.set_visibility("shop", "local").visibility == "local"
        verdicts.clear()
        blocks.save(store, {"computer": False, "sites": []})
        manager.set_visibility("shop", "quick")
        eventually(running)
    finally:
        relay.shutdown()
        relay.server_close()


def test_a_blocked_bot_stops_and_comes_back(store, tmp_path):
    source = tmp_path / "helper"
    source.mkdir()
    (source / "bot.py").write_text("import time\nprint('ready', flush=True)\ntime.sleep(600)\n")
    manager = Manager(store)
    manager.host("bot", source, name="helper")

    def state():
        return describe(store, store.resolve("helper"))

    assert (state()["status"], state()["blocked"]) == ("running", False)
    blocks.save(store, {"computer": False, "sites": [blocks.site_key("helper")]})
    eventually(lambda: state()["blocked"] and state()["status"] == "stopped")
    assert not state()["pid"]
    for attempt in (
        lambda: manager.lifecycle("helper", "restart"),
        lambda: manager.deploy("helper"),
        lambda: manager.host("bot", source, name="helper"),
    ):
        with pytest.raises(SpeiiError, match="turned off helper"):
            attempt()
    assert (source / "bot.py").is_file() and state()["desired_status"] == "running"
    blocks.save(store, {"computer": False, "sites": []})
    eventually(lambda: state()["status"] == "running" and not state()["blocked"])


def test_a_ban_stops_everything_and_an_unban_brings_it_back(store, tmp_path, local_nginx):
    note, helper = tmp_path / "note", tmp_path / "helper"
    for folder in (note, helper):
        folder.mkdir()
    (note / "index.html").write_text("only me")
    (helper / "bot.py").write_text("import time\ntime.sleep(600)\n")
    manager = Manager(store)
    site = manager.host("frontend", note, name="note", share="local")
    manager.host("bot", helper, name="helper")
    page = f"http://127.0.0.1:{site.local_port}/"

    def opens():
        try:
            return httpx.get(page, trust_env=False).text == "only me"
        except httpx.HTTPError:
            return False

    def states():
        return {
            n: s["status"]
            for n, s in read_json(store.home / "runtime.json", {})["services"].items()
        }

    eventually(opens)
    before = (store.home / "services.json").read_bytes()
    blocks.save(store, {"computer": True, "sites": [], "banned": True, "why": "helper: spam"})
    eventually(lambda: not opens() and set(states().values()) == {"stopped"})
    with pytest.raises(SpeiiError, match="This computer is banned.*helper: spam"):
        manager.lifecycle("note", "start")
    # It is remembered when the supervisor starts again.
    stop_daemon(store)
    ensure_daemon(store)
    eventually(lambda: set(states().values()) == {"stopped"})
    assert not opens()
    assert (store.home / "services.json").read_bytes() == before
    assert (note / "index.html").is_file() and (helper / "bot.py").is_file()
    blocks.save(store, {"computer": False, "sites": []})
    eventually(lambda: opens() and set(states().values()) == {"running"})


def test_a_blocked_domain_is_not_served(store, tmp_path, local_nginx):
    services = {
        name: Service(
            name=name,
            type="frontend",
            source=tmp_path,
            full_domain=f"{name}.example.com",
            local_port=port,
        )
        for name, port in (("good", 47901), ("bad", 47902))
    }
    for name in services:
        (store.site(name) / "live").mkdir(parents=True)
    blocks.save(store, {"computer": False, "sites": [blocks.site_key("bad")]})
    nginx = Nginx(store)
    nginx.apply(services)
    sites = {path.stem: path.read_text() for path in nginx.sites.iterdir()}
    assert "good.example.com" in sites["good"]
    assert "bad.example.com" not in sites["bad"] and "127.0.0.1:47902" in sites["bad"]
    assert services["bad"].full_domain == "bad.example.com"  # the saved settings stay


def test_web_app_and_linked_api_share_one_free_address(
    store, tmp_path, local_nginx, fake_cloudflared, free_port, http_app
):
    http_app(tmp_path / "api", body=None)
    source = tmp_path / "web"
    source.mkdir()
    (source / "index.html").write_text("page")
    manager = Manager(store)
    manager.host("backend", tmp_path / "api", port=free_port, install=False)
    web = manager.host("frontend", source, share="local")
    manager.link("web", "api", "/api")
    answer = httpx.get(f"http://127.0.0.1:{web.local_port}/api/ping", trust_env=False)
    assert answer.text == "/ping"
    with pytest.raises(SpeiiError, match="Link an API"):
        manager.set_visibility("api", "quick")


def test_changing_commands_answer_in_json(store, tmp_path):
    source = tmp_path / "worker"
    source.mkdir()
    (source / "bot.py").write_text("import time\nwhile True: time.sleep(1)\n")
    Manager(store).host("bot", source, install=False)
    result = CliRunner().invoke(app, ["--json", "stop", "worker"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["desired_status"] == "stopped"


PUBLISHED = httpx.Response(200, json={"Answer": [{"type": 1, "data": "104.16.0.1"}]})


@pytest.mark.parametrize(
    "dns,answer,ready",
    [
        (PUBLISHED, httpx.Response(200, text="my-site"), True),
        (PUBLISHED, httpx.Response(200, text="<h1>Blocked by your provider</h1>"), False),
        (PUBLISHED, httpx.Response(404, text="my-site"), False),
        (PUBLISHED, httpx.Response(530, text="error code: 1033"), False),
        (PUBLISHED, None, False),
        (httpx.Response(200, json={"Status": 3}), httpx.Response(200, text="my-site"), False),
        (httpx.Response(403, text="blocked"), httpx.Response(200, text="my-site"), True),
    ],
)
def test_address_is_ready_only_when_a_request_comes_back_here(monkeypatch, dns, answer, ready):
    class Now:
        def submit(self, function, *args):
            future = Future()
            future.set_result(function(*args))
            return future

    asked = []

    def respond(request):
        asked.append(request.url.host)
        if request.url.host == "cloudflare-dns.com":
            assert request.url.params["name"] == "a-b.trycloudflare.com"
            return dns
        assert str(request.url) == "https://a-b.trycloudflare.com/.well-known/speiihosting"
        if answer is None:
            raise httpx.ConnectError("name not found")
        return answer

    real = httpx.Client
    monkeypatch.setattr(
        "speiihosting.cloudflare.httpx.Client",
        lambda **kw: real(transport=httpx.MockTransport(respond), **kw),
    )
    tunnel = QuickTunnel("my-site")
    tunnel.line("https://a-b.trycloudflare.com")
    tunnel.poll(Now(), 0)
    assert tunnel.pending is None, "must not ask before the tunnel is connected"
    tunnel.line("Registered tunnel connection")
    tunnel.poll(Now(), 0)
    tunnel.poll(Now(), 1)
    assert tunnel.state()["ready"] is ready
    if dns.status_code == 200 and dns is not PUBLISHED:
        # Looking it up too early makes some providers remember a wrong answer.
        assert asked == ["cloudflare-dns.com"]
    tunnel.reset()
    assert not tunnel.state()["ready"]
