from __future__ import annotations

import mimetypes
import re
import subprocess
import time
import uuid
from functools import lru_cache
from pathlib import Path

import httpx

from . import blocks
from .config import Service, SpeiiError
from .projects import PYTHON_CODE, SERVER_CODE, browser_python
from .storage import Store, atomic_write
from .system import quiet

PROBE_PATH = "/.well-known/speiihosting"
SCRIPT_PATH = PROBE_PATH + "/errors.js"
ERROR_PATH = PROBE_PATH + "/error"


@lru_cache(maxsize=8)
def edits_pages(binary: str, changed: float) -> bool:
    """Whether this Nginx can add a line to a page while it serves it."""
    try:
        result = subprocess.run(
            [binary, "-V"], capture_output=True, text=True, timeout=10, **quiet()
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "http_sub_module" in result.stdout + result.stderr


def quote(path: Path) -> str:
    value = path.as_posix()
    if any(c in value for c in ("\n", "\r", "\0", "$")):
        raise SpeiiError("Nginx paths cannot contain control characters or dollar signs.")
    return '"' + value.replace('"', '\\"') + '"'


def proxy(port: int, prefix: str = "/", strip: bool = False, streaming: bool = False) -> str:
    # A proxy_pass with a variable cannot take the prefix off by itself.
    shorten = f'rewrite "(?s)^{re.escape(prefix)}(.*)$" /$1 break;\n        ' if strip else ""
    # ^~ keeps the static-asset patterns below from capturing API files such as
    # /api/uploads/avatar-1700000000.png and answering 404 from the web root.
    modifier = "" if prefix == "/" else "^~ "
    return f"""    location {modifier}{prefix} {{
        {shorten}proxy_pass http://$speii_{port};
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $speii_scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $speii_connection;
        proxy_read_timeout 300s;
        proxy_connect_timeout 5s;
        proxy_buffering {"off" if streaming else "on"};
    }}
"""


def collects_errors(store: Store) -> bool:
    from .doctor import find_binary

    binary = find_binary("nginx", store)
    return bool(binary) and edits_pages(binary, Path(binary).stat().st_mtime)


def render_site(service: Service, services: dict[str, Service], store: Store) -> str:
    settings = store.settings()
    live = store.site(service.name) / "live"
    headers = "        add_header X-Content-Type-Options nosniff always;\n        add_header Referrer-Policy same-origin always;\n"
    listeners = []
    if service.full_domain:
        listeners.append(f"    listen 127.0.0.1:{settings.nginx_port};")
    if service.local_port:
        listeners.append(f"    listen 127.0.0.1:{service.local_port};")
    text = f"""server {{
{chr(10).join(listeners)}
    server_name {service.full_domain or "_"};
    access_log {quote(store.home / "logs" / (service.name + ".access.log"))} speii;
    location ~ (^|/)\\.(?!well-known(/|$)) {{ deny all; }}
"""
    if service.local_port:
        # Proves that a public address really reaches this service.
        text += (
            f"    location = {PROBE_PATH} {{ access_log off; default_type text/plain; "
            f'return 200 "{service.name}"; }}\n'
        )
    if service.backend:
        backend = services.get(service.backend)
        if backend is None or backend.type != "backend" or not backend.port:
            raise SpeiiError(f"Backend {service.backend!r} is missing or invalid.")
        prefix = service.api_prefix
        if backend.status == "running":
            text += f"    location = {prefix} {{ return 308 {prefix}/; }}\n"
            text += proxy(
                backend.port,
                prefix + "/",
                strip=service.api_strip_prefix,
                streaming=backend.streaming,
            )
        else:
            text += f"    location = {prefix} {{ return 503; }}\n"
            text += f"    location ^~ {prefix}/ {{ return 503; }}\n"
    if service.type == "frontend":
        script = ""
        if service.browser_errors and collects_errors(store):
            log = quote(store.home / "logs" / (service.name + ".browser.log"))
            text += f"""    location = {SCRIPT_PATH} {{
        access_log off;
        default_type text/javascript;
        alias {quote(store.home / "nginx/errors.js")};
        add_header Cache-Control "no-cache";
    }}
    location = {ERROR_PATH} {{
        limit_req zone=speii_errors burst=20 nodelay;
        limit_req_log_level info;
        access_log {log} speii_browser if=$speii_accepted;
        add_header Cache-Control "no-store";
        empty_gif;
    }}
"""
            script = f"""
        sub_filter "<head>" '<head><script src="{SCRIPT_PATH}"></script>';
        sub_filter_last_modified on;"""
        # Older versions copied such files into the public folder.
        private = SERVER_CODE if browser_python(live) else f"{SERVER_CODE}|{PYTHON_CODE}"
        text += f"""    location ~* "{private}" {{ return 404; }}
    root {quote(live)};
    index index.html;
    location ^~ /.well-known/ {{ try_files $uri =404; }}
    location / {{ try_files $uri $uri/ /index.html; add_header Cache-Control "no-cache";{script}
{headers}    }}
    location ~* "[.-][a-f0-9]{{8,64}}\\.(js|css|png|jpg|jpeg|gif|svg|woff2?|ico)$" {{
        try_files $uri =404;
        add_header Cache-Control "public, max-age=31536000, immutable";
{headers}    }}
    location ~* ^/(assets|static)/.*\\.(js|css|png|jpg|jpeg|gif|svg|woff2?|ico)$ {{
        try_files $uri =404;
        add_header Cache-Control "no-cache";
{headers}    }}
"""
    elif service.port:
        if service.framework == "Next.js" and (live / ".next/static").is_dir():
            text += f"""    location /_next/static/ {{
        alias {quote(live / ".next/static")[:-1]}/";
        expires 1y;
        add_header Cache-Control "public, immutable";
{headers}
    }}
"""
        if service.framework == "Django" and (live / "staticfiles").is_dir():
            text += f'    location /static/ {{ alias {quote(live / "staticfiles")[:-1]}/"; expires 1d; }}\n'
        text += proxy(service.port, streaming=service.streaming)
    return text + "}\n"


class Nginx:
    def __init__(self, store: Store):
        self.store = store
        self.root = store.home / "nginx"
        self.conf = self.root / "nginx.conf"
        self.sites = self.root / "speiihosting.d"

    def command(self, *arguments: str) -> list[str]:
        from .doctor import find_binary

        binary = find_binary("nginx", self.store)
        if not binary:
            raise SpeiiError("Nginx is missing. Run speiihos doctor --install.")
        return [binary, "-p", self.root.as_posix() + "/", "-c", str(self.conf), *arguments]

    def main_config(self, services: dict[str, Service] | None = None, revision: str = "") -> str:
        # nginx resolves relative paths (including its startup error log) against
        # the prefix root set by -p.  Create every directory nginx may write into
        # so it can open its startup log even before parsing the config file.
        # This is the root cause of the Windows "CreateFile … logs/error.log …
        # The system cannot find the path specified" error.
        for directory in (
            "logs",  # nginx startup error log lives here under the prefix
            "client_temp",
            "proxy_temp",
            "fastcgi_temp",
            "uwsgi_temp",
            "scgi_temp",
        ):
            (self.root / directory).mkdir(exist_ok=True)
        types: dict[str, list[str]] = {}
        for extension, content_type in {
            **mimetypes.types_map,
            ".js": "application/javascript",
            ".mjs": "application/javascript",
            ".wasm": "application/wasm",
        }.items():
            if extension[1:].isalnum():
                types.setdefault(content_type, []).append(extension[1:])
        mime = "\n".join(
            f"        {key} {' '.join(values)};" for key, values in sorted(types.items())
        )
        upstreams = "\n".join(
            f"    upstream speii_{port} {{ server 127.0.0.1:{port}; keepalive 16; }}\n"
            f"    map $speii_once $speii_{port} {{ default speii_{port}; 1 127.0.0.1:{port}; }}"
            for port in sorted({s.port for s in (services or {}).values() if s.port})
        )
        return f"""worker_processes 1;
pid {quote(self.store.home / "pids/nginx.pid")};
# error_log here uses an absolute path so it works on all platforms, but nginx
# also writes a startup log relative to the -p prefix before reading this file.
# The logs/ directory under the prefix is created by main_config() above.
error_log {quote(self.store.home / "logs/nginx_error.log")} warn;
events {{ worker_connections 1024; }}
http {{
    types {{
{mime}
    }}
    default_type application/octet-stream;
    server_tokens off;
    sendfile on;
    client_max_body_size {self.store.settings().max_upload_mb}m;
    # Never leak the loopback port or scheme in a redirect.
    absolute_redirect off;
    # cloudflared is the only loopback client; recover the visitor address it reports.
    set_real_ip_from 127.0.0.1;
    real_ip_header CF-Connecting-IP;
    client_body_timeout 15s;
    client_header_timeout 15s;
    keepalive_timeout 30s;
    # Increase bucket size to accommodate long subdomain names (e.g. portfolio.example.com).
    # The default of 32 bytes is too small and causes nginx to refuse to start.
    server_names_hash_bucket_size 128;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy same-origin always;
    # Nginx's "combined" format and the time that the answer took.
    log_format speii '$remote_addr - $remote_user [$time_local] "$request" $status '
                     '$body_bytes_sent "$http_referer" "$http_user_agent" $request_time';
    log_format speii_browser escape=json
        '{{"time":"$time_iso8601","args":"$args","agent":"$http_user_agent"}}';
    map $status $speii_accepted {{ default 0; 200 1; }}
    # A broken page, or a prankster, must not fill the disk.
    limit_req_zone $binary_remote_addr zone=speii_errors:1m rate=30r/m;
    access_log {quote(self.store.home / "logs/nginx_access.log")} combined;
    client_body_temp_path {quote(self.root / "client_temp")};
    proxy_temp_path {quote(self.root / "proxy_temp")};
    fastcgi_temp_path {quote(self.root / "fastcgi_temp")};
    uwsgi_temp_path {quote(self.root / "uwsgi_temp")};
    scgi_temp_path {quote(self.root / "scgi_temp")};
    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;
    # An app that crashes on a request closes its connection, which may be in use again
    # by then. Nginx repeats the next request elsewhere, but never one that could save
    # something twice. Those always get a connection of their own.
    map $request_method $speii_once {{ default 0; POST 1; PATCH 1; LOCK 1; }}
    map $speii_once $speii_kept {{ default ''; 1 close; }}
    map $http_upgrade $speii_connection {{ default upgrade; '' $speii_kept; }}
    map $http_x_forwarded_proto $speii_scheme {{ default $scheme; https https; }}
    server {{ listen 127.0.0.1:{self.store.settings().nginx_port} default_server; server_name _;
        location = {PROBE_PATH} {{ access_log off; default_type text/plain; return 200 "{revision}"; }}
        location / {{ return 404; }}
    }}
{upstreams}
    include {quote(self.sites / "*.conf")};
}}
"""

    def signal(self, action: str) -> None:
        result = subprocess.run(
            self.command("-s", action), capture_output=True, text=True, timeout=15, **quiet()
        )
        if result.returncode:
            raise SpeiiError(f"Nginx {action} failed: {result.stderr.strip()}")

    def wait_serving(self, revision: str, timeout: float = 5) -> None:
        """Return once only the new configuration answers.

        A reload is asynchronous: Nginx lets old and new workers accept requests side by
        side for about 100 ms, so one matching answer is not enough.
        """
        url = f"http://127.0.0.1:{self.store.settings().nginx_port}{PROBE_PATH}"
        deadline = time.monotonic() + timeout
        since = None
        while time.monotonic() < deadline:
            try:
                current = httpx.get(url, timeout=1, trust_env=False).text == revision
            except httpx.HTTPError:
                current = False
            since = (since or time.monotonic()) if current else None
            if since and time.monotonic() - since > 0.25:
                return
            time.sleep(0.03)

    def apply(self, services: dict[str, Service]) -> None:
        """Restore the entire managed configuration if validation or reload fails."""
        old = {p: p.read_bytes() for p in [self.conf, *self.sites.iterdir()] if p.is_file()}
        try:
            revision = uuid.uuid4().hex
            atomic_write(self.conf, self.main_config(services, revision))
            script = (Path(__file__).parent / "errors.js").read_text(encoding="utf-8")
            atomic_write(self.root / "errors.js", script)
            for path in self.sites.iterdir():
                if path.suffix in {".conf", ".disabled"}:
                    path.unlink()
            blocked = blocks.blocked(self.store, services)
            for service in services.values():
                if service.name in blocked:
                    service = blocks.on_this_computer_only(service)
                if service.proxied:
                    suffix = ".conf" if service.status == "running" else ".conf.disabled"
                    atomic_write(
                        self.sites / (service.name + suffix),
                        render_site(service, services, self.store),
                    )
            result = subprocess.run(
                self.command("-t"), capture_output=True, text=True, timeout=15, **quiet()
            )
            if result.returncode:
                raise SpeiiError(f"Nginx rejected the configuration: {result.stderr.strip()}")
            from .process import alive

            if alive(self.store, "nginx"):
                self.signal("reload")
                self.wait_serving(revision)
        except Exception:
            for path in [self.conf, *self.sites.iterdir()]:
                if path.is_file():
                    path.unlink()
            for path, data in old.items():
                atomic_write(path, data)
            raise
