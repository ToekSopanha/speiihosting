"""Choosing another data folder before the first project."""

import os
from pathlib import Path

import pytest

from speiihosting import location
from speiihosting.config import Settings, SpeiiError
from speiihosting.manager import Manager
from speiihosting.storage import Store, atomic_write, write_json


@pytest.fixture
def person(tmp_path, monkeypatch):
    """Someone who just installed SpeiiHosting and has a second disk."""
    home, disk = tmp_path / "home", tmp_path / "disk"
    home.mkdir()
    disk.mkdir()
    monkeypatch.delenv("SPEIIHOSTING_HOME", raising=False)
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(home))
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(location.startup, "installed", lambda: False)
    monkeypatch.setattr(location.startup, "configure", lambda *a: pytest.fail("touched autostart"))
    store = Store()
    assert store.home == (home / ".speiihosting").resolve()
    store.save_settings(Settings(autostart=False, max_upload_mb=7))
    write_json(store.home / "welcome.json", {"accepted": "now"})
    return store, disk.resolve()


def test_everything_moves_and_is_found_again(person):
    store, disk = person
    atomic_write(store.env_file("shop"), "KEY=1")
    atomic_write(store.site("shop") / "kept/app.db", "orders of a removed project")
    moved = location.move(store, disk)
    assert moved.home == disk / "SpeiiHosting"
    again = Store()
    assert again.home == moved.home
    assert again.settings().max_upload_mb == 7
    assert again.env_file("shop").read_text() == "KEY=1"
    assert (again.site("shop") / "kept/app.db").read_text() == "orders of a removed project"
    assert (again.home / "welcome.json").is_file()
    # No second copy of secrets and saved data stays behind.
    assert not (store.home / "env").exists()
    assert not (store.home / "sites").exists()
    back = location.move(again, location.default_home())
    assert Store().home == back.home == store.home
    assert Store().settings().max_upload_mb == 7


def test_a_folder_used_before_keeps_its_own_projects(person, tmp_path):
    store, disk = person
    earlier = Store(disk / "SpeiiHosting")
    earlier.save_settings(Settings(autostart=False, max_upload_mb=99))
    assert location.move(store, disk).settings().max_upload_mb == 99
    assert (store.home / "config.json").is_file()


def test_not_possible_with_projects_or_a_fixed_folder(person, tmp_path, monkeypatch):
    store, disk = person
    (tmp_path / "site").mkdir()
    (tmp_path / "site/index.html").write_text("hi")
    for name in ("Nginx.apply", "ensure_daemon", "wait_service"):
        monkeypatch.setattr(f"speiihosting.manager.{name}", lambda *a, **k: None)
    monkeypatch.setattr(Manager, "require", lambda *a: None)
    Manager(store).host("frontend", tmp_path / "site", name="site", share="local")
    with pytest.raises(SpeiiError, match="before you add projects"):
        location.move(store, disk)
    assert Store().home == store.home
    monkeypatch.setenv("SPEIIHOSTING_HOME", str(tmp_path / "fixed"))
    assert location.can_change(Store()) is False


def test_says_why_a_folder_cannot_be_used(person, monkeypatch):
    store, disk = person
    with pytest.raises(SpeiiError, match="does not exist"):
        location.target(disk / "missing")
    with pytest.raises(SpeiiError, match="does not exist"):
        location.target(Path("relative"))
    (disk / "SpeiiHosting").mkdir()
    (disk / "SpeiiHosting/homework.txt").write_text("mine")
    with pytest.raises(SpeiiError, match="other files"):
        location.target(disk)
    (disk / "a$b").mkdir()
    with pytest.raises(SpeiiError, match="character"):
        location.target(disk / "a$b")
    monkeypatch.setenv("OneDrive", str(disk))
    (disk / "new").mkdir()
    with pytest.raises(SpeiiError, match="OneDrive"):
        location.target(disk / "new")
    assert (disk / "SpeiiHosting/homework.txt").read_text() == "mine"


def test_a_failed_move_changes_nothing(person, monkeypatch):
    store, disk = person
    monkeypatch.setattr(location, "point_to", lambda home: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        location.move(store, disk)
    assert list(disk.iterdir()) == []
    assert Store().home == store.home
    assert Store().settings().max_upload_mb == 7


def test_a_missing_drive_is_not_mistaken_for_an_empty_start(person):
    store, disk = person
    moved = location.move(store, disk)
    moved.home.rename(disk / "unplugged")
    with pytest.raises(SpeiiError, match="connect it"):
        Store()
    assert not moved.home.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
def test_folders_that_windows_cannot_host_from(person):
    _, disk = person
    (disk / "គម្រោង").mkdir()
    with pytest.raises(SpeiiError, match="English"):
        location.target(disk / "គម្រោង")
