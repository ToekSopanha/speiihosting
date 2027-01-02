"""Explain a project folder to the graphical app: what it is and what it needs."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import databases, pairs
from .config import Service, SpeiiError
from .packages import read_text
from .projects import (
    browser_python,
    detect,
    has_build,
    has_php,
    has_python,
    manifest,
    project_name,
    python_app,
    static_candidates,
)

NODE_BOTS = {"discord.js", "telegraf", "node-telegram-bot-api", "grammy", "whatsapp-web.js"}
NODE_SERVERS = {"next", "nuxt", "express", "fastify", "koa", "hono", "@nestjs/core", "socket.io"}
PYTHON_BOTS = re.compile(
    r"^\s*(python-telegram-bot|aiogram|discord(\.py)?|py-cord|pytelegrambotapi|telethon|pyrogram)\b",
    re.IGNORECASE | re.MULTILINE,
)
# The first one that a website's package.json names.
WEBSITES = {
    "@angular/core": "Angular",
    "next": "Next.js",
    "nuxt": "Nuxt",
    "astro": "Astro",
    "svelte": "Svelte",
    "vue": "Vue",
    "react": "React",
    "vite": "Vite",
}


def suggest_type(source: Path) -> str | None:
    package = manifest(source)
    dependencies = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    if package:
        if NODE_BOTS & set(dependencies) or (source / "bot.js").is_file():
            return "bot"
        if NODE_SERVERS & set(package.get("dependencies", {})):
            return "dynamic"
        if has_build(source):
            return "frontend"
        if "start" in package.get("scripts", {}):
            return "dynamic"
    if (source / "manage.py").is_file() or (source / "artisan").is_file():
        return "dynamic"
    requirements = source / "requirements.txt"
    if (source / "bot.py").is_file() or (
        requirements.is_file() and PYTHON_BOTS.search(read_text(requirements))
    ):
        return "bot"
    if python_app(source):
        return "dynamic"
    if (source / "index.html").is_file() and browser_python(source):
        return "frontend"
    for name in ("main.py", "app.py"):
        if (source / name).is_file():
            code = read_text(source / name)
            return "dynamic" if re.search(r"\b(FastAPI|Flask)\s*\(", code) else "bot"
    if static_candidates(source):
        return "frontend"
    if any((source / name).is_file() for name in ("index.js", "server.js")):
        return "dynamic"
    return None


def explain(source: Path) -> dict:
    """What the folder is. `pair` is set when it holds a website and its API."""
    details = explain_one(source)
    try:
        details["pair"] = pairs.describe(Path(details["path"]), explain_one)
    except (SpeiiError, OSError):
        details["pair"] = None
    return details


def explain_one(source: Path, settings: dict[str, str] | None = None) -> dict:
    source = source.expanduser()
    if not source.is_dir():
        raise SpeiiError("That folder does not exist. Choose the folder that holds your project.")
    source = source.resolve()
    package = manifest(source)
    kind = suggest_type(source)
    needs = []
    if package or any((source / name).is_file() for name in ("bot.js", "index.js", "server.js")):
        if not shutil.which("npm") or not shutil.which("node"):
            needs.append("node")
    if (source / "artisan").is_file() and not shutil.which("php"):
        needs.append("php")
    framework = None
    runnable = kind == "frontend"
    if kind == "frontend":
        used = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
        framework = next((name for key, name in WEBSITES.items() if key in used), None)
    message = None
    if kind and kind != "frontend" and not needs:
        probe = Service(name="probe", type=kind, source=source, port=8000)
        try:
            detect(probe, source)
            framework, runnable = probe.framework, True
        except SpeiiError as error:
            message = str(error)
    if kind is None:
        message = (
            "SpeiiHosting could not tell how to run this folder. "
            "Pick the folder with your index.html, package.json, main.py or bot file, "
            "or enter the start command yourself."
        )
    if kind in (None, "frontend") and has_php(source):
        message = (
            "SpeiiHosting cannot run PHP files yet, so they are left out. Your other pages work, "
            "but a login or form that needs PHP does not."
            if kind
            else "This is a PHP project. SpeiiHosting can run Laravel, but no other PHP projects yet."
        )
    elif kind == "frontend" and not has_build(source):
        pages = static_candidates(source)
        if len(pages) == 1 and has_python(pages[0]):
            message = (
                "This website runs Python in the browser, so visitors can read its .py files. "
                "Keep passwords out of them."
                if browser_python(pages[0])
                else "Python files are left out of a website, because visitors could read them. "
                "If they are your app, choose Web app and enter its start command."
            )
    node = bool(package)
    return {
        "path": str(source),
        "name": project_name(source, None),
        "type": kind,
        "framework": framework,
        "runnable": runnable,
        "message": message,
        "needs": needs,
        "build": has_build(source),
        "port": (pairs.api_port(source) if node and kind == "dynamic" else None)
        or (3000 if node else 8000),
        "env_example": (source / ".env.example").is_file(),
        "has_env": (source / ".env").is_file(),
        # A website's pages cannot reach a database by themselves.
        **(
            databases.look(source, settings)
            if kind in ("dynamic", "backend", "bot")
            else {"databases": [], "advice": []}
        ),
    }
