"""Find a Telegram bot's public @name, so the developer can look at what it does.

The bot's secret token is used only here, on the user's computer, to ask Telegram
who the bot is. It is never sent to the developer, saved or written to a log.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx

from .config import Service
from .packages import SKIP, read_text
from .security import app_values
from .storage import Store

TOKEN = re.compile(r"(?<![\w:-])\d{6,12}:[A-Za-z0-9_-]{30,50}(?![\w-])")
USERNAME = re.compile(r"[A-Za-z0-9_]{4,32}")
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".json"}
MAX_FILES, MAX_BYTES = 100, 200_000


def find_token(store: Store, service: Service) -> str | None:
    """From the secret settings, or from the code: beginners often write it there."""
    live = store.site(service.name) / "live"
    try:
        for value in app_values(live / ".env", store.env_file(service.name)).values():
            if TOKEN.fullmatch(value.strip()):
                return value.strip()
        for file in code_files(live):
            if found := TOKEN.search(read_text(file)):
                return found[0]
    except (OSError, ValueError):
        pass
    return None


def code_files(folder: Path) -> list[Path]:
    found: list[Path] = []
    folders = [folder]
    while folders and len(found) < MAX_FILES:
        for item in sorted(folders.pop(0).iterdir()):
            if item.is_symlink() or item.name in SKIP:
                continue
            if item.is_dir():
                folders.append(item)
            elif item.suffix in CODE and item.stat().st_size <= MAX_BYTES:
                found.append(item)
    return found[:MAX_FILES]


def who_is(token: str) -> dict | None:
    """The bot's public address and name. Asking does not disturb a running bot."""
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            answer = client.get(f"https://api.telegram.org/bot{token}/getMe").json()["result"]
        username, name = str(answer["username"]), str(answer.get("first_name") or "")
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return None  # never show the error: its text can hold the token
    if not USERNAME.fullmatch(username):
        return None
    return {"url": f"https://t.me/{username}", "title": " ".join(name.split())[:150] or None}
