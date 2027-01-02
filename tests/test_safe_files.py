import json
import os

import pytest

from core import files, focus, habits, hold, mailguard, outbox, projects, shopping
from core.dock import Dock
from core.home_menu import HomeMenu
from core.routines import ownership
from core.tasks import store


@pytest.fixture
def cut(monkeypatch):
    def full(handle):
        raise OSError("disk full")

    return lambda: monkeypatch.setattr(os, "fsync", full)


def hold_item(path, monkeypatch):
    monkeypatch.setattr(hold, "_path", path)
    monkeypatch.setattr(hold, "_items", [{"text": "novo"}])
    return hold._save


def dock(path, monkeypatch):
    d = Dock(path)
    d._items = [{"label": "NOVO"}]
    return d._save


def menu(path, monkeypatch):
    m = HomeMenu(path)
    m._items = [{"label": "NOVO"}]
    return m._save


def patched(module, name, call):
    def build(path, monkeypatch):
        monkeypatch.setattr(module, name, path)
        return call
    return build


STORES = {
    "hold": hold_item, "dock": dock, "menu": menu,
    "habits": patched(habits, "PATH", lambda: habits.record("mejl")),
    "mailguard": patched(mailguard, "PATH", lambda: mailguard._save(["a.rs"])),
    "projects": patched(projects, "STATE", lambda: projects.remember(projects.STATE.parent)),
    "outbox": patched(outbox, "RATE_PATH", lambda: outbox.record_send("viber")),
    "owners": patched(ownership, "OWNERS_PATH", lambda: ownership.set_owner(
        next(r.key for r in ownership.ROUTINES if r.category == ownership.MOVED), ownership.VORTIS)),
    "shopping": lambda path, monkeypatch: lambda: shopping._save({"items": [], "spent": []}, path),
    "tasks": lambda path, monkeypatch: lambda: store.write_json(path, {"a": 1}),
    "focus": lambda path, monkeypatch: lambda: focus.Pomodoro(log_path=path)._record({}),
}


@pytest.mark.parametrize("name", STORES)
def test_an_interrupted_save_keeps_the_previous_file(name, tmp_path, monkeypatch, cut):
    path = tmp_path / "state.json"
    path.write_text("{}", encoding="utf-8")
    save = STORES[name](path, monkeypatch)
    save()
    good = path.read_bytes()
    assert good != b"{}"
    cut()
    try:
        save()
    except OSError:
        pass
    assert path.read_bytes() == good and json.loads(good) is not None
    assert [p.name for p in tmp_path.glob("state*")] == ["state.json"]


def test_a_file_held_for_a_moment_is_still_saved(tmp_path, monkeypatch):
    path, tries, real = tmp_path / "a.json", [], os.replace

    def busy(src, dst):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("scanned")
        real(src, dst)

    monkeypatch.setattr(files.os, "replace", busy)
    files.atomic_write(path, "ž")
    assert path.read_text(encoding="utf-8") == "ž" and len(tries) == 3


def test_text_that_cannot_be_written_leaves_the_file_alone(tmp_path):
    path = tmp_path / "a.json"
    files.atomic_write(path, "staro")
    with pytest.raises(UnicodeEncodeError):
        files.atomic_write(path, "novo\ud800")
    assert path.read_text(encoding="utf-8") == "staro" and len(list(tmp_path.glob("a*"))) == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_permissions_and_links_are_kept(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    files.atomic_write(real, "a")
    real.chmod(0o600)
    link.symlink_to(real)
    files.atomic_write(link, "b")
    assert link.is_symlink() and real.read_text() == "b" and real.stat().st_mode & 0o777 == 0o600
