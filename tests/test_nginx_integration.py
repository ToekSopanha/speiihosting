"""Use a real Nginx if SPEII_TEST_NGINX or a system installation is available.

The tunnel connector and API calls are replaced; no Cloudflare credentials or
public DNS changes are required for this local routing test.
"""

import os
import shutil
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest

from speiihosting.config import Service, SpeiiError
from speiihosting.manager import Manager
from speiihosting.nginx import Nginx

NGINX = os.environ.get("SPEII_TEST_NGINX") or shutil.which("nginx")
pytestmark = pytest.mark.skipif(not NGINX or os.name == "nt", reason="requires POSIX Nginx")


@pytest.mark.parametrize("strip_prefix", [True, False])
def test_real_nginx_spa_proxy_stop_deploy_and_rollback(
    store, tmp_path, monkeypatch, free_port, http_app, strip_prefix
):
    (store.home / "bin/nginx").symlink_to(NGINX)
    connector = store.home / "bin/cloudflared"
    connector.write_text(f"#!{sys.executable}\nimport time\nwhile True: time.sleep(1)\n")
    connector.chmod(0o700)
    settings = store.settings()
    settings.nginx_port = free_port
    settings.default_domain = "example.com"
    settings.tunnel_id, settings.tunnel_token = "test-tunnel", "test-token"
    store.save_settings(settings)
    monkeypatch.setattr("speiihosting.cloudflare.sync_routes", lambda *args, **kw: None)
    monkeypatch.setattr("speiihosting.cloudflare.Cloudflare.bind", lambda *args, **kw: None)
    source = tmp_path / "web"
    source.mkdir()
    (source / "index.html").write_text("<h1>release one</h1>")
    (source / "assets").mkdir()
    (source / "assets/app.1234abcd.js").write_text("console.log('hashed');")
    (source / "assets/logo.svg").write_text("<svg></svg>")
    (source / ".env").write_text("SHOULD_NEVER_BE_SERVED=secret")
    backend = tmp_path / "api"
    http_app(backend, body=None)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        backend_port = sock.getsockname()[1]
    manager = Manager(store)
    manager.host("backend", backend, port=backend_port, install=False)
    front = manager.host("frontend", source, subdomain="web", install=False)
    assert front.backend is None
    manager.link(front.name, "api", "/api", strip_prefix=strip_prefix)
    other = manager.host("frontend", source, name="other", subdomain="other", install=False)
    with httpx.Client(
        base_url=f"http://127.0.0.1:{free_port}",
        headers={"Host": front.full_domain},
        trust_env=False,
    ) as client:
        assert "release one" in client.get("/some/client/route").text
        assert client.get("/.env").status_code == 403
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/").headers["cache-control"] == "no-cache"
        assert "immutable" in client.get("/assets/app.1234abcd.js").headers["cache-control"]
        assert "immutable" not in client.get("/assets/logo.svg").headers["cache-control"]
        assert client.get("/assets/logo.svg").headers["x-content-type-options"] == "nosniff"
        expected_path = "/ping?limit=2" if strip_prefix else "/api/ping?limit=2"
        assert client.get("/api/ping?limit=2").text == expected_path
        (source / "index.html").write_text("<h1>release two</h1>")
        assert "release one" in client.get("/").text
        manager.deploy(front.name, install=False)
        assert "release two" in client.get("/").text
        assert client.get("/api/ping?limit=2").text == expected_path
        manager.deploy(front.name, rollback=True, install=False)
        assert "release one" in client.get("/").text
        assert client.get("/api/ping?limit=2").text == expected_path
        manager.lifecycle(front.name, "stop")
        assert client.get("/").status_code == 404
        assert (store.home / "nginx/speiihosting.d/web.conf.disabled").exists()
        manager.lifecycle(front.name, "start")
        assert "release one" in client.get("/").text
        assert client.get("/api/ping?limit=2").text == expected_path
        # A build failure must preserve the serving files and previous release.
        service = store.resolve(front.name)
        service.build_command = '"' + sys.executable + '" -c "raise SystemExit(1)"'
        services = store.services()
        services[front.name] = service
        store.save_services(services)
        with pytest.raises(SpeiiError, match="command failed"):
            manager.deploy(front.name, install=False)
        assert "release one" in client.get("/").text
    manager.remove(front.name)
    manager.remove(other.name)


class ClosingApp(threading.Thread):
    """Answers one request, and hangs up when the same connection brings another one.

    An app that crashes on a request does this: its answer arrives first, and the
    connection closes a moment later.
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.seen: list[str] = []
        self.start()

    def run(self):
        while True:
            try:
                connection = self.listener.accept()[0]
            except OSError:
                return
            threading.Thread(target=self.answer, args=(connection,), daemon=True).start()

    def answer(self, connection):
        with connection, connection.makefile("rb") as request:
            line = request.readline().decode()
            length = 0
            while (header := request.readline().decode().strip().lower()) != "":
                if header.startswith("content-length:"):
                    length = int(header.partition(":")[2])
            request.read(length)
            if line:
                self.seen.append(line.rpartition(" ")[0])
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                request.readline()


@pytest.mark.parametrize("strip_prefix", [True, False])
def test_a_request_is_not_lost_when_the_app_closes_its_connection(
    store, tmp_path, local_nginx, strip_prefix
):
    backend = ClosingApp()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    web = Service(
        name="web",
        type="frontend",
        source=tmp_path,
        backend="api",
        api_strip_prefix=strip_prefix,
        local_port=port,
    )
    api = Service(name="api", type="backend", source=tmp_path, port=backend.port)
    (store.site("web") / "live").mkdir(parents=True)
    nginx = Nginx(store)
    nginx.apply({"web": web, "api": api})
    process = subprocess.Popen(nginx.command("-g", "daemon off;"))
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            wait_for(client)
            sent = []
            for method in ("POST", "POST", "GET", "POST", "PATCH", "GET", "PATCH", "PUT", "DELETE"):
                for path in ("/orders/1", "/a%20b/%E1%9E%9F?x=1%202&y=a+b", "/line%0Abreak"):
                    sent.append(f"{method} {'' if strip_prefix else '/api'}{path}")
                    answer = client.request(method, "/api" + path)
                    assert answer.status_code == 200, sent[-1]
        # Each request arrived once, with the same address.
        assert backend.seen == sent
    finally:
        process.terminate()
        process.wait(10)
        backend.listener.close()


def wait_for(client) -> None:
    for _ in range(100):
        try:
            client.get("/")
            return
        except httpx.TransportError:
            time.sleep(0.05)
    raise AssertionError("Nginx did not start")
