"""Code for a server must never reach a visitor of a website: it often has a password in it."""

import httpx
import pytest

from speiihosting.detection import explain
from speiihosting.manager import Manager
from speiihosting.nginx import Nginx
from speiihosting.projects import copy_source

SECRET = 'connect(password="TEST-PASSWORD")'
CODE = (
    "database.py",
    "Config.PY",
    "app.pyw",
    "db.py~",
    "db.py.bak",
    "tools/send.py",
    "admin.rb",
    "login.jsp",
    "Database.java",
    "Startup.cs",
    "main.go",
    "login.aspx",
    "form.cgi",
    "form.pl",
    "config.ini",
    "prod.env",
    "web.config",
)
PAGES = ("index.html", "learn.py.html", "py.js", "happy.png", "notebook.ipynb", "data.json")
# Each of these runs Python in the visitor's browser, so the visitor needs the files.
IN_BROWSER = (
    '<script type="py" src="./main.py"></script>',
    "<script type='mpy' src='main.py'></script>",
    "<py-script src=main.py></py-script>",
    '<body onload="brython()"><script type="text/python" src="main.py"></script>',
    "<script>const python = await loadPyodide();</script>",
    "<script>Sk.configure({output: show, read: load});</script>",
    '<script type="module">import {mount} from "https://cdn.example/npm/@stlite/browser";</script>',
)


def website(folder, page="page"):
    for name in (*CODE, *PAGES):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SECRET if name in CODE else page if name == "index.html" else "page")
    return folder


def files(folder):
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def test_server_code_stays_out_of_a_public_copy(tmp_path):
    source = website(tmp_path / "school")
    copy_source(source, tmp_path / "public", public=True)
    assert files(tmp_path / "public") == set(PAGES)
    # A project that runs code needs all of it.
    copy_source(source, tmp_path / "private")
    assert files(tmp_path / "private") == {*CODE, *PAGES}


@pytest.mark.parametrize("page", IN_BROWSER)
def test_python_for_the_browser_is_still_public(tmp_path, page):
    source = website(tmp_path / "game", page)
    copy_source(source, tmp_path / "public", public=True)
    assert files(tmp_path / "public") == {*PAGES, "database.py", "Config.PY", "tools/send.py"}


@pytest.mark.parametrize(
    "page",
    [
        "<p>Learn Python and PyScript with main.py</p>",
        "<pre>&lt;script type=&quot;py&quot;&gt;</pre>",
        '<form action="login.py"><script type="text/javascript" src="py.js"></script>',
    ],
)
def test_a_page_about_python_does_not_open_the_files(tmp_path, page):
    source = website(tmp_path / "course", page)
    copy_source(source, tmp_path / "public", public=True)
    assert files(tmp_path / "public") == set(PAGES)


def test_visitors_cannot_read_server_code_that_an_older_version_published(
    store, tmp_path, local_nginx, free_port, http_app
):
    source = website(tmp_path / "school")
    http_app(tmp_path / "api", body=None)
    manager = Manager(store)
    manager.host("backend", tmp_path / "api", name="api", port=free_port, install=False)
    site = manager.host("frontend", source, name="school", share="local", backend="api")
    assert "Python" in manager.notes[0]
    live = store.site("school") / "live"
    website(live)  # Version 0.6.0 copied everything except PHP.
    with httpx.Client(base_url=f"http://127.0.0.1:{site.local_port}", trust_env=False) as web:
        for name in CODE:
            for path in (name, name + "?id=1", name.replace(".", "%2e"), "x/../" + name):
                answer = web.get("/" + path)
                assert (answer.status_code, "TEST-PASSWORD" in answer.text) == (404, False), path
            assert "TEST-PASSWORD" not in web.get(f"/{name}/").text
        for name in PAGES:
            assert web.get("/" + name).text == "page", name
        # The API has its own addresses, whatever they look like.
        assert web.get("/api/list.py").text == "/list.py"
        # The same old website, but its page runs Python in the browser.
        (live / "index.html").write_text(IN_BROWSER[0])
        Nginx(store).apply(store.services())
        assert web.get("/database.py").status_code == 200
        assert web.get("/db.py.bak").status_code == 404


def test_an_update_and_going_back_follow_the_pages(store, tmp_path, local_nginx):
    source = website(tmp_path / "game")
    manager = Manager(store)
    site = manager.host("frontend", source, name="game", share="local")
    live, previous = store.site("game") / "live", store.site("game") / "previous"
    with httpx.Client(base_url=f"http://127.0.0.1:{site.local_port}", trust_env=False) as web:
        assert web.get("/database.py").status_code == 404
        (source / "index.html").write_text(IN_BROWSER[0])
        manager.notes.clear()
        manager.deploy("game", install=False)
        assert "visitors can read" in manager.notes[0]
        assert web.get("/database.py").status_code == 200
        assert web.get("/config.ini").status_code == 404
        # The version before was made by 0.6.0, so the code is in it.
        website(previous)
        manager.deploy("game", rollback=True)
        assert (live / "database.py").is_file()
        assert web.get("/database.py").status_code == 404


@pytest.mark.parametrize(
    "names,words",
    [
        (("index.html", "database.py"), "left out"),
        (("index.html", "tools/send.py"), "left out"),
        (("index.html",), None),
        (("index.html", "venv/x/test.py"), None),
        (("public/index.html", "build_pages.py"), None),
    ],
)
def test_the_user_hears_that_python_files_are_left_out(tmp_path, names, words):
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    result = explain(tmp_path)
    assert result["type"] == "frontend"
    assert words in result["message"] if words else result["message"] is None


def test_the_user_hears_that_python_for_the_browser_is_public(tmp_path):
    (tmp_path / "index.html").write_text(IN_BROWSER[0])
    (tmp_path / "main.py").write_text("x")
    (tmp_path / "helper.py").write_text("x")
    result = explain(tmp_path)
    assert result["type"] == "frontend"  # main.py alone would be a bot
    assert "visitors can read" in result["message"]


def test_scripts_beside_a_built_website_are_not_mentioned(tmp_path):
    (tmp_path / "package.json").write_text('{"scripts": {"build": "x"}}')
    (tmp_path / "index.html").write_text("x")
    (tmp_path / "deploy.py").write_text("x")
    assert explain(tmp_path)["message"] is None
