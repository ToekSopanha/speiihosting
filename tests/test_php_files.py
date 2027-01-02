"""PHP code must never reach a visitor: it often has a database password in it."""

import httpx
import pytest

from speiihosting.detection import explain
from speiihosting.manager import Manager
from speiihosting.projects import copy_source, has_php

LOGIN = '<?php $db = new mysqli("localhost", "root", "TEST-PASSWORD", "school");'
CODE = (
    "login.php",
    "ADMIN.PHP",
    "old.php5",
    "login.php~",
    "config.php.bak",
    "config.php.old",
    "header.phtml",
    "database.inc",
    "includes/config.php",
)
PAGES = ("index.html", "login.php.html", "php.js", "learn-php.html", "incoming.png")


def website(folder):
    for name in (*CODE, *PAGES):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(LOGIN if name in CODE else "page")
    return folder


def files(folder):
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def test_php_code_stays_out_of_a_public_copy(tmp_path):
    source = website(tmp_path / "school")
    copy_source(source, tmp_path / "public", public=True)
    assert files(tmp_path / "public") == set(PAGES)
    # A project that runs code, such as Laravel, needs them.
    copy_source(source, tmp_path / "private")
    assert files(tmp_path / "private") == {*CODE, *PAGES}


def test_visitors_cannot_read_php_code_that_an_older_version_published(
    store, tmp_path, local_nginx, free_port, http_app
):
    source = website(tmp_path / "school")
    http_app(tmp_path / "api", body=None)
    manager = Manager(store)
    manager.host("backend", tmp_path / "api", name="api", port=free_port, install=False)
    site = manager.host("frontend", source, name="school", share="local", backend="api")
    assert "PHP" in manager.notes[0]
    live = store.site("school") / "live"
    website(live)  # Version 0.5.1 copied everything.
    with httpx.Client(base_url=f"http://127.0.0.1:{site.local_port}", trust_env=False) as web:
        for name in CODE:
            for path in (name, name + "?id=1", name.replace(".", "%2e"), "x/../" + name):
                answer = web.get("/" + path)
                assert (answer.status_code, "TEST-PASSWORD" in answer.text) == (404, False), path
            assert "TEST-PASSWORD" not in web.get(f"/{name}/").text
        for name in PAGES:
            assert web.get("/" + name).text == "page", name
        # The API has its own addresses, whatever they look like.
        assert web.get("/api/list.php").text == "/list.php"
    # The next update also takes the old files away.
    (source / "index.html").write_text("new")
    manager.notes.clear()
    manager.deploy("school", install=False)
    assert files(live) == set(PAGES)
    assert "PHP" in manager.notes[0]


@pytest.mark.parametrize(
    "names,kind,words",
    [
        (("index.html", "login.php"), "frontend", "left out"),
        (("index.html", "admin/Login.PHP"), "frontend", "left out"),
        (("index.php",), None, "Laravel"),
        (("index.html",), "frontend", None),
        (("index.html", "node_modules/x/test.php"), "frontend", None),
        (("notes.txt",), None, "could not tell"),
    ],
)
def test_the_user_hears_that_php_does_not_run(tmp_path, names, kind, words):
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    result = explain(tmp_path)
    assert result["type"] == kind
    assert words in result["message"] if words else result["message"] is None


def test_laravel_is_not_told_that_php_does_not_run(tmp_path, monkeypatch):
    (tmp_path / "artisan").write_text("x")
    (tmp_path / "index.php").write_text("x")
    monkeypatch.setattr("speiihosting.detection.shutil.which", lambda name: name)
    monkeypatch.setattr("speiihosting.projects.executable", lambda name: name)
    result = explain(tmp_path)
    assert (result["type"], result["framework"], result["message"]) == ("dynamic", "Laravel", None)


def test_a_built_website_leaves_php_code_out_too(store, tmp_path, monkeypatch):
    source = tmp_path / "shop"
    source.mkdir()
    (source / "index.html").write_text("source")
    monkeypatch.setattr("speiihosting.manager.ensure_daemon", lambda _: None)
    monkeypatch.setattr("speiihosting.manager.wait_service", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.manager.prepare", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.nginx.Nginx.apply", lambda *a, **kw: None)
    monkeypatch.setattr("speiihosting.doctor.find_binary", lambda *a: "found")
    monkeypatch.setattr(
        "speiihosting.manager.run_build", lambda command, cwd, *a: website(cwd / "dist")
    )
    manager = Manager(store)
    manager.host("frontend", source, directory=source / "dist", build="x", share="local")
    assert files(store.site("shop") / "live") == set(PAGES)
    assert "PHP" in manager.notes[0]


def test_php_in_the_folder_of_the_api_is_not_about_the_website(tmp_path):
    website(tmp_path / "api")
    (tmp_path / "index.html").write_text("page")
    assert has_php(tmp_path)
    assert not has_php(tmp_path, tmp_path / "api")
