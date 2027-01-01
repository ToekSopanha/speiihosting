"""Find the Python packages a small project needs when it has no requirements.txt.

Beginners often send only their app.py. Only well-known packages from this list are
ever installed: an import name is not always the package name, and installing a
guessed name could bring in a stranger's harmful package.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

KNOWN = {
    # websites and APIs
    "django": "django",
    "fastapi": "fastapi",
    "flask": "flask",
    "flask_bcrypt": "flask-bcrypt",
    "flask_cors": "flask-cors",
    "flask_jwt_extended": "flask-jwt-extended",
    "flask_login": "flask-login",
    "flask_mail": "flask-mail",
    "flask_migrate": "flask-migrate",
    "flask_socketio": "flask-socketio",
    "flask_sqlalchemy": "flask-sqlalchemy",
    "flask_wtf": "flask-wtf",
    "corsheaders": "django-cors-headers",
    "crispy_forms": "django-crispy-forms",
    "rest_framework": "djangorestframework",
    "whitenoise": "whitenoise",
    "jinja2": "jinja2",
    "multipart": "python-multipart",
    "pydantic": "pydantic",
    "wtforms": "wtforms",
    # bots
    "aiogram": "aiogram",
    "discord": "discord.py",
    "pyrogram": "pyrogram",
    "telebot": "pytelegrambotapi",
    "telegram": "python-telegram-bot",
    "telethon": "telethon",
    # data, files and the web
    "aiohttp": "aiohttp",
    "anthropic": "anthropic",
    "apscheduler": "apscheduler",
    "bcrypt": "bcrypt",
    "bs4": "beautifulsoup4",
    "cryptography": "cryptography",
    "dotenv": "python-dotenv",
    "google.genai": "google-genai",
    "google.generativeai": "google-generativeai",
    "httpx": "httpx",
    "jwt": "pyjwt",
    "lxml": "lxml",
    "matplotlib": "matplotlib",
    "mysql.connector": "mysql-connector-python",
    "numpy": "numpy",
    "openai": "openai",
    "openpyxl": "openpyxl",
    "pandas": "pandas",
    "PIL": "pillow",
    "psycopg2": "psycopg2-binary",
    "pymongo": "pymongo",
    "pymysql": "pymysql",
    "pytz": "pytz",
    "qrcode": "qrcode",
    "requests": "requests",
    "schedule": "schedule",
    "sklearn": "scikit-learn",
    "sqlalchemy": "sqlalchemy",
    "yaml": "pyyaml",
}
SKIP = {"node_modules", "venv", ".venv", "env", "__pycache__", ".git", "site-packages"}
MAX_FILES = 300


def read_text(path: Path) -> str:
    """Windows PowerShell saves `pip freeze > requirements.txt` as UTF-16."""
    data = path.read_bytes()
    utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")
    return data.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")


def python_files(project: Path) -> list[Path]:
    found: list[Path] = []
    for folder, folders, files in os.walk(project):
        folders[:] = sorted(name for name in folders if name not in SKIP)
        found += [Path(folder) / name for name in sorted(files) if name.endswith(".py")]
        if len(found) >= MAX_FILES:
            break
    return found[:MAX_FILES]


def imports(code: str) -> set[str]:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    return names


def needed(project: Path) -> tuple[list[str], list[str]]:
    """The packages to install, and imports that are in no list."""
    files = python_files(project)
    own = {file.stem for file in files} | {file.parent.name for file in files}
    packages, unknown = set(), set()
    for file in files:
        code = read_text(file)
        names = imports(code)
        if file.name == "settings.py":  # Django names its apps in plain text
            names |= {name for name in KNOWN if re.search(rf"""["']{re.escape(name)}["'.]""", code)}
        for name in names:
            parts = name.split(".")
            top = parts[0]
            package = KNOWN.get(".".join(parts[:2])) or KNOWN.get(top)
            if top in own or top in sys.stdlib_module_names:
                continue
            if package:
                packages.add(package)
            elif not any(known.startswith(top + ".") for known in KNOWN):
                unknown.add(top)
    return sorted(packages), sorted(unknown)
