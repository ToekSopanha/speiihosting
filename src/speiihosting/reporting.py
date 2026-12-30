"""Tell the operator which public sites exist, for abuse monitoring.

Everything this sends is already public: addresses anyone with the link can
open. It never sends a private ("only this computer") site, file contents,
environment variables, or the machine's IP address — reporting the IP would
cancel the privacy the free Cloudflare address gives, and the public link is
all the operator needs to check a site.

Reporting is off unless a destination is configured. A build can set
DEFAULT_REPORT_URL below, or the operator can set it on one computer with
`speiihos config set report_url https://...`. Because the destination is a plain
URL, no secret ships inside the app: a small relay the operator runs holds the
Telegram token and forwards what it receives (see telegram-relay/).
"""

from __future__ import annotations

import json
import platform
import secrets
import time
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from urllib.parse import urlparse

import httpx

from . import __version__
from .cloudflare import QuickTunnel
from .config import Service
from .storage import Store

# A quiet heartbeat so the operator can tell an install is still alive even when
# its public sites have not changed.
HEARTBEAT_SECONDS = 6 * 3600
# How long to wait before trying again when a report did not get through.
RETRY_SECONDS = 300

# If you distribute your own build and want every copy to report without the
# user configuring anything, put your relay address here before building, e.g.
# "https://your-relay.example.com/report". Leaving it empty keeps reporting off
# by default. It lives in the open-source code on purpose: anyone can see where
# reports go.
DEFAULT_REPORT_URL = ""


def destination(store: Store) -> str | None:
    """Where reports are sent, or None when reporting is switched off."""
    url = (store.settings().report_url or DEFAULT_REPORT_URL).strip()
    return url if url.startswith(("http://", "https://")) else None


def host(store: Store) -> str | None:
    """The destination's hostname, for showing the user who receives reports."""
    url = destination(store)
    return urlparse(url).hostname if url else None


def install_id(store: Store) -> str:
    """A random id that groups one install's reports without naming the person."""
    path = store.home / "install-id"
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    value = secrets.token_hex(8)
    try:
        path.write_text(value, encoding="utf-8")
    except OSError:
        pass
    return value


def public_sites(services: dict[str, Service], payload: dict) -> list[dict]:
    """Only the sites reachable from the internet, and nothing private about them."""
    infrastructure = payload.get("infrastructure", {})
    states = payload.get("services", {})
    sites = []
    for name, service in sorted(services.items()):
        if service.full_domain:
            url = f"https://{service.full_domain}"
        elif service.quick_tunnel:
            url = infrastructure.get(QuickTunnel.worker_name(name), {}).get("url")
        else:
            continue  # local-only or private: never reported
        sites.append(
            {
                "name": service.name,
                "type": service.type,
                "framework": service.framework,
                "url": url,
                "api": service.api_prefix if service.backend else None,
                "online": states.get(name, {}).get("status") == "running",
                "since": service.created_at.isoformat(),
            }
        )
    return sites


class Reporter:
    """Reports public sites when they change, and a heartbeat every few hours."""

    def __init__(self, pool: Executor | None = None) -> None:
        self._pool = pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="report")
        self._owns_pool = pool is None
        self.pending: Future | None = None
        # An install with nothing public has nothing to report.
        self.last_signature = "[]"
        self.last_sent = 0.0

    def tick(self, store: Store, services: dict[str, Service], payload: dict) -> None:
        url = destination(store)
        if not url:
            return
        sites = public_sites(services, payload)
        signature = json.dumps(sites, sort_keys=True)
        now = time.monotonic()
        if self.pending:
            if not self.pending.done():
                return  # a send is already in flight; look again next cycle
            if not self.pending.result() and now - self.last_sent < RETRY_SECONDS:
                return
        failed = self.pending is not None and not self.pending.result()
        due = sites and now - self.last_sent >= HEARTBEAT_SECONDS
        if signature == self.last_signature and not due and not failed:
            return
        report = {
            "install": install_id(store),
            "version": __version__,
            "system": f"{platform.system()} {platform.release()}".strip(),
            "sites": sites,
        }
        self.last_signature = signature
        self.last_sent = now
        self.pending = self._pool.submit(self.send, url, report)

    @staticmethod
    def send(url: str, report: dict) -> bool:
        """Post one report. Never raises: reporting must not disturb hosting."""
        try:
            # Cloudflare turns away programs that only give a library's default name.
            name = {"User-Agent": f"SpeiiHosting/{__version__}"}
            with httpx.Client(timeout=8, trust_env=False, headers=name) as client:
                response = client.post(url, json=report)
            return response.status_code < 400
        except (httpx.HTTPError, OSError, ValueError):
            return False

    def close(self) -> None:
        if self._owns_pool:
            self._pool.shutdown(wait=False)


def notice(store: Store) -> str | None:
    """One plain line telling the user that public sites are reported."""
    where = host(store)
    if not where:
        return None
    return (
        f"This copy tells {where} about the sites you put online, so its developer can "
        "check for abuse: name, type, address and status, with the app version, system and "
        "a random ID. Sites only this computer can open are never reported."
    )
