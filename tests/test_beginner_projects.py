"""Small projects must work on a computer that has nothing installed."""

import os
import shutil
import sys

import pytest

from speiihosting import packages, projects, system
from speiihosting.config import Service
from speiihosting.detection import suggest_type


@pytest.fixture
def project(tmp_path):
    def write(**files):
        folder = tmp_path / "project"
        folder.mkdir(exist_ok=True)
        for name, text in files.items():
            path = folder / (name.replace("__", "/") + ".py")
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
        return folder

    return write


def test_known_packages_are_found_and_strangers_are_not_installed(project):
    folder = project(
        app="import os, requests\nfrom flask import Flask\nfrom flask_login import current_user\n"
        "from dotenv import load_dotenv\nimport helpers, reqeusts\nfrom . import models\n",
        helpers="from PIL import Image\nimport mysql.connector\n",
        broken="import numpy\nthis is broken(",
        venv__lib="import pandas",
    )
    found, unknown = packages.needed(folder)
    assert found == [
        "flask",
        "flask-login",
        "mysql-connector-python",
        "pillow",
        "python-dotenv",
        "requests",
    ]
    assert unknown == ["reqeusts"]  # a typing mistake must never be installed


def test_django_apps_are_found_in_the_settings(project):
    folder = project(
        manage="import django",
        site__settings='INSTALLED_APPS = ["django.contrib.admin", "rest_framework", "blog"]',
        blog__models="from django.db import models",
    )
    assert packages.needed(folder) == (["django", "djangorestframework"], [])


@pytest.mark.parametrize(
    ("kind", "code", "expected"),
    [
        ("dynamic", "from flask import Flask\napp = Flask(__name__)", {"flask"}),
        ("dynamic", "from fastapi import FastAPI\napp = FastAPI()", {"fastapi", "uvicorn"}),
        ("bot", "import telebot", {"pytelegrambotapi"}),
    ],
)
def test_a_project_without_a_list_of_packages_gets_them(
    store, tmp_path, project, monkeypatch, kind, code, expected
):
    ran = []
    monkeypatch.setattr(projects, "run_build", lambda command, *_: ran.append(command))
    folder = project(app=code)
    site = store.site("first")
    (site / "environments").mkdir(parents=True)

    def prepare(**values):
        ran.clear()
        for old in (site / "environments").iterdir():
            shutil.rmtree(old)
        service = Service(name="first", type=kind, source=folder, port=8000, **values)
        try:
            projects.prepare(service, folder, site, tmp_path / "build.log")
        except FileNotFoundError:
            pass  # the pretend build made no environment to mark as ready
        return {word for command in ran if "pip" in command for word in command[4:]}

    assert expected <= prepare()
    assert "Installing what your code uses" in (tmp_path / "build.log").read_text()
    assert expected - {"uvicorn"} <= prepare(custom_command="python app.py")
    # A list made by the developer is the truth.
    (folder / "requirements.txt").write_text("requests\n")
    assert not (expected - {"uvicorn"}) & prepare()


def test_a_list_saved_by_powershell_is_understood(project):
    folder = project(run="print(1)")
    (folder / "requirements.txt").write_bytes("aiogram==3.0\n".encode("utf-16"))
    assert suggest_type(folder) == "bot"


def test_the_node_inside_the_app_is_used_only_when_there_is_no_other(tmp_path, monkeypatch):
    folder = tmp_path / "speii-bin/node" / ("" if os.name == "nt" else "bin")
    own = tmp_path / "own"
    name = "node.exe" if os.name == "nt" else "node"
    for place in (folder, own):
        place.mkdir(parents=True)
        (place / name).write_text("")
        (place / name).chmod(0o755)
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert shutil.which("node") is None
    system.add_bundled_tools()
    system.add_bundled_tools()
    assert os.path.samefile(shutil.which("node"), folder / name)
    assert os.environ["PATH"].count("speii-bin") == 1
    monkeypatch.setenv("PATH", str(own))
    system.add_bundled_tools()
    assert os.path.samefile(shutil.which("node"), own / name)
