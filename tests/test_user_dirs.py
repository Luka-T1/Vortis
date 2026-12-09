import os
from pathlib import Path

from core import user_dirs


def test_folder_always_exists():
    for name in user_dirs.NAMES:
        assert user_dirs.folder(name).is_dir()


def test_unknown_name_is_none():
    assert user_dirs.find("nonsense") is None
    assert user_dirs.folder("nonsense") == Path.home()


def test_xdg_reads_user_dirs_file(tmp_path, monkeypatch):
    home = tmp_path / "home"
    desk = home / "Bureau"
    desk.mkdir(parents=True)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/Bureau"\nXDG_MUSIC_DIR="$HOME/"\n', encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    monkeypatch.delenv("XDG_DESKTOP_DIR", raising=False)
    assert os.path.normpath(user_dirs._xdg("desktop")) == os.path.normpath(str(desk))
    assert user_dirs._xdg("music") is None          # set to $HOME itself means none


def test_windows_known_folder_when_on_windows():
    if os.name != "nt":
        return
    assert user_dirs._windows("desktop")
