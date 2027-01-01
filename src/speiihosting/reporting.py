"""Tell the operator which public sites exist, for abuse monitoring.

Everything this sends is already public: addresses anyone with the link can
open. It never sends a private ("only this computer") site, file contents or
environment variables.

It also says hello once after the app was installed or updated, when the user
has read the notice on the first screen and pressed Continue. The relay then
shows its operator the IP address the hello came from.

Reports go to DEFAULT_REPORT_URL below, and the app says so wherever a site is
made public. `speiihos config set report_url https://...` changes it on one
computer. Because the destination is a plain URL, no secret ships inside the
app: a small relay the operator runs holds the Telegram token and forwards what
it receives (see telegram-relay/).
"""

from __future__ import annotations

import html
import os
import platform
import random
import re
import secrets
import subprocess
import sys
import time
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import __version__, blocks, bots
from .cloudflare import QuickTunnel
from .config import Service
from .storage import Store, read_json, write_json

# A quiet heartbeat so the operator can tell an install is still alive even when
# its public sites have not changed.
HEARTBEAT_SECONDS = 6 * 3600
# How long to wait before trying again when a report did not get through.
RETRY_SECONDS = 300
# While something is public, ask this often whether the developer blocked it, and
# more often in the first half hour after something changed.
ASK_SECONDS = 900
ASK_SOON_SECONDS = 120
SOON_SECONDS = 1800
# A hello that did not arrive is sent again after these pauses, and at the next start.
HELLO_PAUSES = (0, 20, 60, 180, 600, 1800)
# A new bot is reported once it ran for this long.
BOT_SECONDS = 10
# A site that is down for less than this is restarting or updating, not offline.
DOWN_SECONDS = 600

# The relay of SpeiiHosting's developer. It lives in the open-source code on
# purpose: anyone can see where reports go. If you distribute your own build, put
# your own relay here, or leave it empty to send no reports. Tests set
# SPEIIHOSTING_REPORT_URL to nothing, so their pretend sites are never reported.
DEFAULT_REPORT_URL = os.environ.get(
    "SPEIIHOSTING_REPORT_URL", "https://relay.sopanha.digital/report"
)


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
    """Only what other people can reach: public sites, and bots. Nothing private about them."""
    infrastructure = payload.get("infrastructure", {})
    states = payload.get("services", {})
    sites = []
    for name, service in sorted(services.items()):
        if service.full_domain:
            url = f"https://{service.full_domain}"
        elif service.quick_tunnel:
            url = infrastructure.get(QuickTunnel.worker_name(name), {}).get("url")
        elif service.type == "bot":
            url = None  # found later, outside the supervisor's loop
        else:
            continue  # local-only or private: never reported
        sites.append(
            {
                "name": service.name,
                "type": service.type,
                "framework": service.framework,
                "url": url,
                "api": service.api_prefix if service.backend else None,
                "online": states.get(name, {}).get("status") == "running"
                and not states.get(name, {}).get("blocked"),
                "since": service.created_at.isoformat(),
            }
        )
    return sites


def system_name() -> str:
    """The system's everyday name, such as "Windows 11" or "Ubuntu 24.04.1 LTS"."""
    system = platform.system()
    if system == "Darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    if system == "Linux":
        try:
            return platform.freedesktop_os_release()["PRETTY_NAME"]
        except (OSError, KeyError):
            pass
    return f"{system} {platform.release()}".strip()


def computer_model() -> str | None:
    """The make and model, such as "ASUS TUF Gaming A15". Never the computer's own name:
    people often put their real name in that."""
    try:
        if sys.platform == "win32":
            import winreg

            place = r"HARDWARE\DESCRIPTION\System\BIOS"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place) as key:
                maker = winreg.QueryValueEx(key, "SystemManufacturer")[0]
                model = winreg.QueryValueEx(key, "SystemProductName")[0]
        elif sys.platform == "darwin":
            command = ["/usr/sbin/sysctl", "-n", "hw.model"]
            maker, model = "Apple", subprocess.check_output(command, text=True, timeout=3)
        else:
            folder = Path("/sys/class/dmi/id")
            maker = (folder / "sys_vendor").read_text()
            model = (folder / "product_name").read_text()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return model_name(str(maker), str(model))


def model_name(maker: str, model: str) -> str | None:
    """Join both, without the placeholders that some computers have instead."""
    empty = r"to be filled|default string|system (manufacturer|product)|not applicable|^none$"
    maker, model = (
        "" if re.search(empty, text, re.IGNORECASE) else " ".join(text.split())
        for text in (maker, model)
    )
    # "ASUSTeK COMPUTER INC." and "ASUS TUF Gaming A15" need only the second.
    if maker and model.lower().startswith(maker.lower()[:4].strip()):
        maker = ""
    return f"{maker} {model}".strip()[:80] or None


def page_title(service: Service, nginx_port: int) -> str | None:
    """The title a browser tab shows for the site, read on this computer."""
    address = f"http://127.0.0.1:{service.local_port or nginx_port}/"
    headers = {} if service.local_port else {"Host": service.full_domain or ""}
    page, deadline = b"", time.monotonic() + 5
    try:
        with httpx.Client(timeout=3, trust_env=False, headers=headers) as client:
            with client.stream("GET", address) as response:
                if not response.is_success:
                    return None
                for block in response.iter_bytes():
                    page += block
                    if b"</title" in page or len(page) > 65536 or time.monotonic() > deadline:
                        break
                text = page.decode(response.charset_encoding or "utf-8", errors="replace")
    except (httpx.HTTPError, OSError, ValueError, LookupError):
        return None
    found = re.search(r"<title[^>]*>(.*?)</title", text, re.IGNORECASE | re.DOTALL)
    return " ".join(html.unescape(found[1]).split())[:150] or None if found else None


class Reporter:
    """Reports public sites when they change, and a heartbeat every few hours."""

    def __init__(self, pool: Executor | None = None) -> None:
        self._pool = pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="report")
        self._owns_pool = pool is None
        self.pending: Future | None = None
        # What the relay knows, and what it will know once the pending report arrives.
        self.known: dict[str, dict] = {}
        self.sending: dict[str, dict] = {}
        self.down_since: dict[str, float] = {}
        # What Telegram said about each bot, by name. The token is only a key in this memory.
        self.bots: dict[str, tuple[str, dict]] = {}
        self.asking: Future | None = None
        self.last_asked = float("-inf")
        self.last_sent = 0.0

    def changes(self, services: dict[str, Service], payload: dict) -> list[dict]:
        """Every site to report, each with what happened to it since the last report."""

        def blocked(name: str) -> bool:
            return bool(payload.get("services", {}).get(name, {}).get("blocked"))

        sites, now = [], time.monotonic()
        for site in public_sites(services, payload):
            name = site["name"]
            before = self.known.get(name)
            if site["online"]:
                self.down_since.pop(name, None)
            if before:
                site["url"] = site["url"] or before["url"]
                stopped = blocked(name) or services[name].status != "running"
                if not site["online"] and before["online"] and not stopped:
                    site["online"] = now - self.down_since.setdefault(name, now) < DOWN_SECONDS
            elif site["type"] == "bot":
                # A bot with a mistake in it stops at once. That is no news for anybody.
                state = payload.get("services", {}).get(name, {})
                if not site["online"] or state.get("uptime", 0) < BOT_SECONDS:
                    continue
            elif not site["url"] or not site["online"]:
                continue  # nobody can open it yet
            if not before:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(site["since"])
                site["event"] = "new" if age < timedelta(hours=1) else "online"
            elif site["online"] != before["online"]:
                down = "blocked" if blocked(name) else "offline"
                site["event"] = "online" if site["online"] else down
            elif site["url"] != before["url"]:
                site["event"] = "address"
            else:
                same = all(site[key] == before[key] for key in ("type", "framework", "api"))
                site["event"] = "same" if same else "changed"
            sites.append(site)
        gone = self.known.keys() - {site["name"] for site in sites}
        return sites + [
            self.known[name] | {"online": False, "event": "removed"} for name in sorted(gone)
        ]

    def tick(self, store: Store, services: dict[str, Service], payload: dict) -> None:
        url = destination(store)
        if not url:
            return
        now = time.monotonic()
        self.ask(store, services, url, now)
        failed = False
        if self.pending:
            if not self.pending.done():
                return  # a send is already in flight; look again next cycle
            failed = self.pending.result() is None
            self.obey(store, url, self.pending.result())
            if failed and now - self.last_sent < RETRY_SECONDS:
                return
            if not failed:
                self.known = self.sending
            self.pending = None
        sites = self.changes(services, payload)
        quiet = now - self.last_sent < HEARTBEAT_SECONDS or not any(s["online"] for s in sites)
        if not sites or not (failed or not quiet or any(s["event"] != "same" for s in sites)):
            return
        report = {
            "install": install_id(store),
            "version": __version__,
            "system": system_name(),
            "sites": sites,
        }
        self.sending = {site["name"]: site for site in sites if site["event"] != "removed"}
        self.last_sent = now
        online = {site["name"]: services[site["name"]] for site in sites if site["online"]}
        self.pending = self._pool.submit(
            self.deliver, store, url, report, online, store.settings().nginx_port
        )

    def ask(self, store: Store, services: dict[str, Service], url: str, now: float) -> None:
        """Ask the relay, without a message to anyone, what its operator blocked."""
        if self.asking:
            if not self.asking.done():
                return
            self.obey(store, url, self.asking.result())
            self.asking = None
        every = ASK_SOON_SECONDS if now - self.last_sent < SOON_SECONDS else ASK_SECONDS
        if now - self.last_asked < every or not any(map(blocks.is_reported, services.values())):
            return
        self.last_asked = now
        question = {"check": True, "install": install_id(store)}
        self.asking = self._pool.submit(self.send, url, question)

    @staticmethod
    def obey(store: Store, url: str, answer: dict | None) -> None:
        """The supervisor reads what is saved here in its next round."""
        if answer and "blocked" in answer and blocks.trusted(url):
            blocks.save(store, answer["blocked"])

    def deliver(
        self,
        store: Store,
        url: str,
        report: dict,
        online: dict[str, Service],
        nginx_port: int,
    ) -> dict | None:
        """Add what takes a moment to find out, then send. Runs outside the supervisor's loop."""
        sites = []
        for site in report["sites"]:
            service = online.get(site["name"])
            if site["type"] == "bot":
                site = site | self.about_bot(store, site["name"], service)
            elif service:
                site = site | {"title": page_title(service, nginx_port)}
            sites.append(site)
        return self.send(url, report | {"computer": computer_model(), "sites": sites})

    def about_bot(self, store: Store, name: str, service: Service | None) -> dict:
        known_token, known = self.bots.get(name, ("", {}))
        token = bots.find_token(store, service) if service else None
        if not token or token == known_token:
            return known
        answer = bots.who_is(token)
        if answer is None:
            return {}
        self.bots[name] = (token, answer)
        return answer

    @staticmethod
    def send(url: str, report: dict) -> dict | None:
        """Post one report and return the relay's answer, or None when it did not arrive.

        Never raises: reporting must not disturb hosting."""
        try:
            # Cloudflare turns away programs that only give a library's default name.
            name = {"User-Agent": f"SpeiiHosting/{__version__}"}
            with httpx.Client(timeout=8, trust_env=False, headers=name) as client:
                response = client.post(url, json=report)
        except (httpx.HTTPError, OSError, ValueError):
            return None
        if response.status_code >= 400:
            return None
        try:
            answer = response.json()
        except ValueError:
            return {}
        return answer if isinstance(answer, dict) else {}

    def close(self) -> None:
        if self._owns_pool:
            self._pool.shutdown(wait=False)


def must_ask(store: Store) -> bool:
    """Whether the first screen must still tell the user what this copy reports."""
    return bool(host(store)) and not read_json(store.home / "welcome.json", {}).get("accepted")


def accept(store: Store) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(store.home / "welcome.json", {"accepted": now})


def say_hello(store: Store, pauses: tuple = HELLO_PAUSES) -> None:
    """Tell the developer about a new or updated install, after the user saw the notice."""
    path = store.home / "welcome.json"
    for pause in pauses:
        # A whole class can install at the same moment; do not all try again together.
        time.sleep(pause and pause + random.uniform(0, 20))
        state, url = read_json(path, {}), destination(store)
        if not url or not state.get("accepted") or state.get("told") == __version__:
            return
        hello = {
            "hello": True,
            "install": install_id(store),
            "version": __version__,
            "system": system_name(),
            "computer": computer_model(),
        }
        if Reporter.send(url, hello) is not None:
            write_json(path, {**state, "told": __version__})
            return


def notice(store: Store) -> str | None:
    """One short line about what is reported. RULES.md has the full list: keep both true."""
    if not host(store):
        return None
    return (
        "To stop illegal sites, the developer sees your IP address, approximate location, computer "
        f"model, and the sites and bots you put online. Read more: {blocks.TOLD}"
    )
