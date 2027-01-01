import os
import random
import socket

import pytest

# Tests make pretend public sites. Nobody should get real reports about them.
os.environ["SPEIIHOSTING_REPORT_URL"] = ""

from speiihosting.config import Settings
from speiihosting.process import stop_daemon
from speiihosting.storage import Store


@pytest.fixture(autouse=True)
def private_ports(monkeypatch):
    """Test runs started side by side must not pick the same first free port."""
    monkeypatch.setattr("speiihosting.manager.LOCAL_PORTS", random.randrange(42000, 48000))


@pytest.fixture
def http_app():
    """Write a concurrent loopback app without depending on runner DNS settings."""

    def write(source, code=200, body="ready"):
        source.mkdir(exist_ok=True)
        payload = repr(body.encode()) if body is not None else "self.path.encode()"
        (source / "main.py").write_text(
            "from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler\n"
            "from socketserver import TCPServer\n"
            "from pathlib import Path\nimport os\n"
            "class LocalHTTPServer(ThreadingHTTPServer):\n"
            " def server_bind(self):\n"
            "  TCPServer.server_bind(self)\n"
            "  self.server_name = 'localhost'\n"
            "  self.server_port = self.server_address[1]\n"
            "class Handler(BaseHTTPRequestHandler):\n"
            " timeout = 2\n"
            " def do_GET(self):\n"
            "  code = 503 if (Path(os.environ['SPEII_DATA_DIR'])/'unhealthy').exists() "
            f"else {code}\n"
            f"  body = {payload}\n"
            "  self.send_response(code)\n"
            "  self.send_header('Content-Length', str(len(body)))\n"
            "  self.end_headers()\n"
            "  self.wfile.write(body)\n"
            "LocalHTTPServer(('127.0.0.1',int(os.environ['PORT'])),Handler).serve_forever()\n"
        )

    return write


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    value = item.funcargs.get("store")
    if report.failed and value is not None:
        # Preserve bounded runtime evidence in CI output before fixture teardown.
        # Configuration and credential files are deliberately excluded.
        paths = [value.home / "runtime.json", *sorted((value.home / "logs").glob("*.log"))]
        for path in paths:
            try:
                with path.open("rb") as handle:
                    handle.seek(max(0, path.stat().st_size - 8192))
                    tail = handle.read(8192).decode("utf-8", errors="replace")
            except OSError:
                continue
            report.sections.append((f"SpeiiHosting {path.name}", tail))


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "state"
    monkeypatch.setenv("SPEIIHOSTING_HOME", str(home))
    value = Store(home)
    value.save_settings(Settings(autostart=False))
    yield value
    stop_daemon(value)


@pytest.fixture
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def local_nginx(store):
    """A real Nginx on a private port, or a skip where none is installed."""
    import shutil

    binary = os.environ.get("SPEII_TEST_NGINX") or shutil.which("nginx")
    if not binary or os.name == "nt":
        pytest.skip("requires POSIX Nginx")
    (store.home / "bin/nginx").symlink_to(binary)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = store.settings()
    settings.nginx_port = port
    store.save_settings(settings)
    return port


@pytest.fixture
def fake_cloudflared(store):
    """Prints what cloudflared prints for a temporary address, without any network."""
    import sys

    connector = store.home / "bin/cloudflared"
    connector.write_text(
        f"#!{sys.executable}\nimport sys, time\n"
        "print('INF Requesting new quick Tunnel on trycloudflare.com...', flush=True)\n"
        "print('INF |  https://calm-river-test.trycloudflare.com  |', flush=True)\n"
        "print('INF Registered tunnel connection connIndex=0', flush=True)\n"
        "print('ARGS ' + ' '.join(sys.argv[1:]), flush=True)\n"
        "time.sleep(600)\n"
    )
    connector.chmod(0o700)
    return connector


def pytest_runtest_logreport(report):
    """Name a failed test on the GitHub run page, which anyone can read without the log."""
    if report.failed and os.environ.get("GITHUB_ACTIONS"):
        path, line, _ = report.location
        reason = str(report.longreprtext)[-1500:]
        for character, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
            reason = reason.replace(character, code)
        title = report.nodeid.replace(",", " ").replace("::", " ")
        print(f"\n::error file={path},line={(line or 0) + 1},title={title}::{reason}", flush=True)
