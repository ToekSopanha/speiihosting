"""Publishing without a domain, using a stand-in for cloudflared."""

import json
import time
from concurrent.futures import Future

import httpx
import pytest
from typer.testing import CliRunner

from speiihosting.cli import app
from speiihosting.cloudflare import QuickTunnel
from speiihosting.config import SpeiiError
from speiihosting.inspection import describe
from speiihosting.manager import Manager
from speiihosting.project_config import options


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
    assert tunnel.state() == {"url": None, "connected": False, "ready": False}
    tunnel.line("INF |  https://two-words-here.trycloudflare.com   |")
    tunnel.line("INF Registered tunnel connection connIndex=0")
    assert tunnel.state() == {
        "url": "https://two-words-here.trycloudflare.com",
        "connected": True,
        "ready": False,
    }
    tunnel.reset()
    assert tunnel.state()["url"] is None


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
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    received, senders = [], set()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append(json.loads(body))
            senders.add(self.headers["User-Agent"])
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
    (shared / "index.html").write_text("everyone")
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
    assert report["version"] and report["install"]
    # Cloudflare, where a relay can run, refuses a library's default name.
    assert senders == {f"SpeiiHosting/{report['version']}"}
    # No report ever mentions the private site, its folder, or an IP address.
    for message in received:
        blob = json.dumps(message)
        assert "secret" not in blob
        assert str(tmp_path) not in blob
    relay.shutdown()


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
