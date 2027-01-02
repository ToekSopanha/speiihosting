"""What the developer turned off, because it breaks RULES.md.

The relay that receives reports also answers what its operator blocked. A blocked
site is no longer public, and a blocked bot is stopped. Sites still work on this
computer, and other projects go on. On a banned computer nothing runs until the
ban is taken back. All files always stay, and nothing from the relay is ever run
as a program.
"""

from __future__ import annotations

import hashlib
from urllib.parse import urlparse

from .config import Service, SpeiiError
from .storage import Store, read_json, write_json

HELP = "https://github.com/ToekSopanha/speiihosting/issues"
RULES = "https://github.com/ToekSopanha/speiihosting/blob/main/RULES.md"
TOLD = f"{RULES}#what-the-app-tells-its-developer"
DOWNLOAD = "https://github.com/ToekSopanha/speiihosting/releases/latest"


def site_key(name: str) -> str:
    """How the relay names a site. Keep it the same as siteKey in worker.js."""
    return hashlib.sha256(name.encode()).hexdigest()[:16]


def trusted(url: str) -> bool:
    """On a plain http:// connection, anyone on the way could send a block."""
    address = urlparse(url)
    return address.scheme == "https" or address.hostname in {"127.0.0.1", "localhost", "::1"}


def load(store: Store) -> dict:
    """The relay's last answer. It is empty until the relay answered once."""
    value = read_json(store.home / "blocked.json", {})
    return value if isinstance(value, dict) else {}


def save(store: Store, answer: object) -> None:
    """Remember what the relay said, so a restart does not make a blocked site public."""
    if not isinstance(answer, dict) or not isinstance(answer.get("sites"), list):
        return
    sites = sorted({key for key in answer["sites"][:1000] if isinstance(key, str)})
    value: dict = {"computer": answer.get("computer") is True, "sites": sites}
    if answer.get("banned") is True:
        value |= {"banned": True, "why": one_line(answer.get("why"), 300)}
    if isinstance(answer.get("review"), dict):
        value["review"] = {
            str(key)[:16]: state
            for key, state in list(answer["review"].items())[:100]
            if state in {"open", "kept"}
        }
    if value != load(store):
        write_json(store.home / "blocked.json", value)


def one_line(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def covers(state: dict, name: str) -> bool:
    return state.get("computer") is True or site_key(name) in state.get("sites", [])


def banned(store: Store) -> dict | None:
    """Why this computer is banned, and what became of the user's question about it."""
    state = load(store)
    if state.get("banned") is not True:
        return None
    return {"why": str(state.get("why") or ""), "review": review(state, "")}


def review(state: dict, key: str) -> str | None:
    """ "open" while a question waits for an answer, "kept" when the answer was no."""
    answers = state.get("review")
    return answers.get(key) if isinstance(answers, dict) else None


def is_public(service: Service) -> bool:
    return bool(service.full_domain or service.quick_tunnel)


def is_reported(service: Service) -> bool:
    """What other people can reach. A bot talks to them without a web address."""
    return is_public(service) or service.type == "bot"


def blocked(store: Store, services: dict[str, Service]) -> set[str]:
    """The names of the sites and bots that other people must not reach."""
    state = load(store)
    return {s.name for s in services.values() if is_reported(s) and covers(state, s.name)}


def without_blocked_bots(services: dict[str, Service], names: set[str]) -> dict[str, Service]:
    """A bot has no address to take away, so the supervisor treats it as stopped."""
    return {
        name: service.model_copy(update={"status": "stopped"})
        if name in names and service.type == "bot"
        else service
        for name, service in services.items()
    }


def all_stopped(services: dict[str, Service]) -> dict[str, Service]:
    """On a banned computer. The saved settings stay, so everything can come back."""
    return {
        name: service.model_copy(update={"status": "stopped"}) for name, service in services.items()
    }


def on_this_computer_only(service: Service) -> Service:
    private = service.model_copy(deep=True)
    private.full_domain, private.quick_tunnel = None, False
    return private


def require_not_banned(store: Store) -> None:
    ban = banned(store)
    if ban:
        why = f" Reason: {ban['why']}." if ban["why"] else ""
        raise SpeiiError(
            f"This computer is banned from SpeiiHosting for breaking the rules ({RULES}).{why} "
            f"Your files stay where they are. If this is a mistake, write to {HELP}"
        )


def require_allowed(store: Store, name: str, kind: str = "") -> None:
    require_not_banned(store)
    state = load(store)
    if covers(state, name):
        what = "public sites and bots on this computer" if state.get("computer") else name
        instead = "" if kind == "bot" else 'You can still choose "Only this computer". '
        raise SpeiiError(
            f"SpeiiHosting's developer turned off {what} for breaking the rules ({RULES}). "
            f"{instead}If this is a mistake, write to {HELP}"
        )
