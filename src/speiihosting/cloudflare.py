from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import Executor, Future

import httpx

from .config import Service, Settings, SpeiiError
from .storage import Store, atomic_write
from .system import quiet


class Cloudflare:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        self.client = client or httpx.Client(
            base_url="https://api.cloudflare.com/client/v4/",
            headers={
                "Authorization": "Bearer "
                + (
                    settings.cloudflare_api_token.get_secret_value()
                    if settings.cloudflare_api_token
                    else ""
                )
            },
            timeout=30,
            transport=httpx.HTTPTransport(retries=2),
        )

    def close(self) -> None:
        self.client.close()

    def request(self, method: str, path: str, **kwargs):
        try:
            for attempt in range(3):
                response = self.client.request(method, path.lstrip("/"), **kwargs)
                if (
                    method in {"GET", "PUT"}
                    and response.status_code in {429, 502, 503}
                    and attempt < 2
                ):
                    time.sleep(attempt + 1)
                    continue
                break
            data = response.json()
            if response.is_error or not data.get("success", False):
                messages = "; ".join(e.get("message", "API error") for e in data.get("errors", []))
                raise SpeiiError(
                    f"Cloudflare {response.status_code}: {messages or 'request failed'}"
                )
            return data
        except (httpx.HTTPError, ValueError) as error:
            # No request headers, bodies, or tokens in diagnostics.
            raise SpeiiError(
                "Cloudflare could not be reached or returned an invalid response."
            ) from error

    def zones(self) -> list[dict]:
        items = []
        page = 1
        while True:
            data = self.request("GET", "zones", params={"page": page, "per_page": 50})
            items.extend(data["result"])
            if page >= data.get("result_info", {}).get("total_pages", 1):
                return items
            page += 1

    def zone_for(self, hostname: str) -> dict:
        matches = [
            z for z in self.zones() if hostname == z["name"] or hostname.endswith("." + z["name"])
        ]
        if not matches:
            raise SpeiiError(
                f"No accessible Cloudflare zone for {hostname}. Token needs Zone Read and DNS Edit."
            )
        zone = max(matches, key=lambda z: len(z["name"]))
        if zone["account"]["id"] != self.settings.cloudflare_account_id:
            raise SpeiiError("The domain and tunnel must belong to the same Cloudflare account.")
        return zone

    @property
    def tunnel_path(self) -> str:
        if not self.settings.cloudflare_account_id or not self.settings.tunnel_id:
            raise SpeiiError("Run speiihos init to configure a Cloudflare tunnel.")
        return (
            f"accounts/{self.settings.cloudflare_account_id}/cfd_tunnel/{self.settings.tunnel_id}"
        )

    def create_tunnel(self) -> None:
        result = self.request(
            "POST",
            f"accounts/{self.settings.cloudflare_account_id}/cfd_tunnel",
            json={"name": self.settings.tunnel_name, "config_src": "cloudflare"},
        )["result"]
        self.settings.tunnel_id = result["id"]
        self.settings.tunnel_token = self.request("GET", self.tunnel_path + "/token")["result"]

    def bind(self, service: Service) -> None:
        zone = self.zone_for(service.full_domain)
        service.zone_id = zone["id"]
        target = f"{self.settings.tunnel_id}.cfargotunnel.com"
        endpoint = f"zones/{zone['id']}/dns_records"
        records = self.request("GET", endpoint, params={"name": service.full_domain})["result"]
        if records:
            if (
                len(records) != 1
                or records[0]["type"] != "CNAME"
                or records[0]["content"] != target
                or not records[0].get("proxied")
            ):
                raise SpeiiError(
                    f"DNS already exists for {service.full_domain}; it was left unchanged."
                )
            service.dns_record_id = records[0]["id"]
            return
        record = self.request(
            "POST",
            endpoint,
            json={
                "type": "CNAME",
                "name": service.full_domain,
                "content": target,
                "proxied": True,
                "ttl": 1,
            },
        )["result"]
        service.dns_record_id = record["id"]
        service.dns_owned = True

    def unbind(self, service: Service) -> None:
        if not service.dns_record_id or not service.zone_id or not service.dns_owned:
            return
        endpoint = f"zones/{service.zone_id}/dns_records/{service.dns_record_id}"
        record = self.request("GET", endpoint)["result"]
        if (
            record["type"] != "CNAME"
            or record["content"] != f"{self.settings.tunnel_id}.cfargotunnel.com"
        ):
            raise SpeiiError("DNS record changed outside Speii; refusing to delete it.")
        self.request("DELETE", endpoint)

    def configure(
        self, services: dict[str, Service], store: Store, old_domains: set[str] | None = None
    ) -> None:
        current = self.request("GET", self.tunnel_path + "/configurations")["result"]
        config = current.get("config") or {}
        owned = (old_domains or set()) | {s.full_domain for s in services.values() if s.full_domain}
        rules = [
            r for r in config.get("ingress", []) if r.get("hostname") and r["hostname"] not in owned
        ]
        rules.extend(
            {
                "hostname": s.full_domain,
                "service": f"http://127.0.0.1:{self.settings.nginx_port}",
                "originRequest": {"httpHostHeader": s.full_domain},
            }
            for s in services.values()
            if s.full_domain and s.status == "running"
        )
        rules.append({"service": "http_status:404"})
        config["ingress"] = rules
        self.request("PUT", self.tunnel_path + "/configurations", json={"config": config})
        atomic_write(store.home / "tunnel.yml", json.dumps(config, indent=2))

    def purge(self, service: Service) -> None:
        if not service.zone_id or not service.full_domain:
            raise SpeiiError("This service has no Cloudflare zone to purge.")
        # URL purges do not invalidate arbitrary SPA assets. Whole-zone purges require
        # explicit --all-zone, rather than evicting other sites unexpectedly.
        self.request(
            "POST",
            f"zones/{service.zone_id}/purge_cache",
            json={
                "files": [
                    f"https://{service.full_domain}/",
                    f"https://{service.full_domain}/index.html",
                ]
            },
        )


def local_command(store: Store, *args: str) -> subprocess.CompletedProcess:
    from .doctor import find_binary

    binary = find_binary("cloudflared", store)
    if not binary:
        raise SpeiiError("cloudflared is missing. Run speiihos doctor --install.")
    result = subprocess.run([binary, *args], text=True, capture_output=True, **quiet())
    if result.returncode:
        raise SpeiiError(f"cloudflared failed: {result.stderr.strip()}")
    return result


def configure_local(store: Store, services: dict[str, Service]) -> None:
    settings = store.settings()
    rules = [
        {
            "hostname": s.full_domain,
            "service": f"http://127.0.0.1:{settings.nginx_port}",
            "originRequest": {"httpHostHeader": s.full_domain},
        }
        for s in services.values()
        if s.full_domain and s.status == "running"
    ]
    rules.append({"service": "http_status:404"})
    path = store.home / "tunnel.yml"
    data = json.dumps(
        {
            "tunnel": settings.tunnel_id,
            "credentials-file": str(settings.tunnel_credentials),
            "ingress": rules,
        },
        indent=2,
    )
    if not path.exists() or path.read_text(encoding="utf-8") != data:
        atomic_write(path, data)


def sync_routes(
    store: Store, services: dict[str, Service], old_domains: set[str] | None = None
) -> None:
    settings = store.settings()
    if settings.tunnel_mode == "local":
        configure_local(store, services)
    else:
        client = Cloudflare(settings)
        try:
            client.configure(services, store, old_domains)
        finally:
            client.close()


def refresh_cache(store: Store, service: Service) -> list[str]:
    """Make visitors see a new release at once; a failure never undoes the deployment."""
    if service.type != "frontend" or not service.zone_id:
        return []
    client = Cloudflare(store.settings())
    try:
        client.purge(service)
        return []
    except (SpeiiError, httpx.HTTPError):
        return ["Deployment succeeded; cache purge failed. Retry speiihos purge."]
    finally:
        client.close()


def choose_zone(zones: list[dict], domain: str) -> dict:
    matches = [z for z in zones if z["name"] == domain.lower().rstrip(".")]
    if len(matches) != 1:
        raise SpeiiError("That domain is not accessible to this token.")
    return matches[0]


def connect(store: Store, settings: Settings, client: Cloudflare, zone: dict) -> None:
    """Attach one of the user's Cloudflare domains. The caller holds the registry lock."""
    import socket

    if settings.tunnel_id and settings.cloudflare_account_id != zone["account"]["id"]:
        raise SpeiiError(
            "Existing tunnel belongs to another account. Use a separate SPEIIHOSTING_HOME."
        )
    settings.default_domain = zone["name"]
    settings.cloudflare_account_id = zone["account"]["id"]
    settings.tunnel_name = f"speiihosting-{socket.gethostname()}"[:63]
    if not settings.tunnel_id or settings.tunnel_mode != "remote":
        client.create_tunnel()
    else:
        settings.tunnel_token = client.request("GET", client.tunnel_path + "/token")["result"]
    settings.tunnel_mode = "remote"
    store.save_settings(settings)
    client.configure(store.services(), store)


class QuickTunnel:
    """Learns the temporary address that cloudflared prints for an account-free tunnel."""

    ADDRESS = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
    # "quick tunnel provisioning failed with status 500", in older versions
    # 'Error unmarshaling QuickTunnel response: ... status_code="500 Internal Server Error"'.
    REFUSED = re.compile(r"quick ?tunnel.*\bstatus(?:_code)?[ =\"]+([45]\d\d)", re.IGNORECASE)
    UNREACHED = "failed to request quick Tunnel"

    # Cloudflare registers the connection first and publishes the DNS name later,
    # often after a minute or more. Report the address as ready only once a
    # request through it comes back to this computer.
    CHECK_SECONDS = 5
    SLOW_CHECK_SECONDS = 30

    def __init__(self, service: str = ""):
        self.service = service
        self.pending: Future | None = None
        # Kept while cloudflared starts again, until it gets an address.
        self.problem: str | None = None
        self.reset()

    def reset(self) -> None:
        self.url: str | None = None
        self.connected = False
        self.ready = False
        self.checks = 0
        self.next_check = 0.0

    def poll(self, pool: Executor, now: float) -> None:
        """Called by the supervisor loop; the request itself runs in its worker pool."""
        if self.pending:
            if not self.pending.done():
                return
            url, reached = self.pending.result()
            self.pending = None
            # Ignore an answer about an address that has been replaced meanwhile.
            if url == self.url:
                self.ready = reached
        if self.ready or not (self.url and self.connected) or now < self.next_check:
            return
        self.checks += 1
        self.next_check = now + (
            self.CHECK_SECONDS if self.checks < 60 else self.SLOW_CHECK_SECONDS
        )
        self.pending = pool.submit(self.reach, self.url, self.service)

    @staticmethod
    def published(client: httpx.Client, host: str) -> bool:
        try:
            answer = client.get(
                "https://cloudflare-dns.com/dns-query",
                params={"name": host, "type": "A"},
                headers={"accept": "application/dns-json"},
            )
            answer.raise_for_status()
            return bool(answer.json().get("Answer"))
        except (httpx.HTTPError, ValueError, AttributeError):
            return True  # This network blocks the question; try the address itself.

    @staticmethod
    def reach(url: str, service: str) -> tuple[str, bool]:
        """Internet providers may answer unknown names themselves, so compare the content.

        They may also remember such an answer for minutes. Ask Cloudflare whether the
        name exists before this computer looks it up in the normal way.
        """
        from .nginx import PROBE_PATH

        try:
            with httpx.Client(timeout=8, trust_env=False) as client:
                if not QuickTunnel.published(client, url.removeprefix("https://")):
                    return url, False
                response = client.get(url + PROBE_PATH)
            return url, response.status_code == 200 and response.text == service
        except (httpx.HTTPError, OSError, ValueError):
            return url, False

    def line(self, text: str) -> None:
        match = self.ADDRESS.search(text)
        if match:
            self.url = match.group()
            self.problem = None
        elif refused := self.REFUSED.search(text):
            self.problem = (
                f"Cloudflare did not give a free address (error {refused[1]}). "
                "The problem is at Cloudflare, not in your project."
            )
        elif self.UNREACHED in text:
            self.problem = "This computer could not reach Cloudflare. Check the internet."
        if "Registered tunnel connection" in text:
            self.connected = True

    def state(self) -> dict:
        return {
            "url": self.url,
            "connected": self.connected,
            "ready": self.ready,
            "problem": self.problem,
        }

    @staticmethod
    def worker_name(service: str) -> str:
        # A dot cannot appear in a service name, so this never collides with one.
        return f"{service}.tunnel"

    @staticmethod
    def command(binary: str, config: str, port: int) -> list[str]:
        # An explicit empty config stops cloudflared from reading rules that belong
        # to the user's own tunnels in ~/.cloudflared/config.yml.
        return [
            binary,
            "tunnel",
            "--config",
            config,
            "--no-autoupdate",
            "--url",
            f"http://127.0.0.1:{port}",
        ]
