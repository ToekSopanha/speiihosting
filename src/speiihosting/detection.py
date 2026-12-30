"""Explain a project folder to the graphical app: what it is and what it needs."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .config import Service, SpeiiError
from .projects import detect, has_build, manifest, project_name, static_candidates

NODE_BOTS = {"discord.js", "telegraf", "node-telegram-bot-api", "grammy", "whatsapp-web.js"}
NODE_SERVERS = {"next", "nuxt", "express", "fastify", "koa", "hono", "@nestjs/core", "socket.io"}
PYTHON_BOTS = re.compile(
    r"^\s*(python-telegram-bot|aiogram|discord(\.py)?|py-cord|pytelegrambotapi|telethon|pyrogram)\b",
    re.IGNORECASE | re.MULTILINE,
)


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
        requirements.is_file()
        and PYTHON_BOTS.search(requirements.read_text(encoding="utf-8", errors="replace"))
    ):
        return "bot"
    for name in ("main.py", "app.py"):
        if (source / name).is_file():
            code = (source / name).read_text(encoding="utf-8", errors="replace")
            return "dynamic" if re.search(r"\b(FastAPI|Flask)\s*\(", code) else "bot"
    if static_candidates(source):
        return "frontend"
    if any((source / name).is_file() for name in ("index.js", "server.js")):
        return "dynamic"
    return None


def explain(source: Path) -> dict:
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
        "port": 3000 if node else 8000,
        "env_example": (source / ".env.example").is_file(),
        "has_env": (source / ".env").is_file(),
    }
