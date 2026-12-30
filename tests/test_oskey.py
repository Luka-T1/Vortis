"""Off Windows the keys in the settings file are encrypted too, with a key that is not beside them."""
from __future__ import annotations

import json
import stat
import sys

import pytest

from core import oskey, secretstore as S

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows uses DPAPI")


@pytest.fixture
def key_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path))

    def none():
        raise oskey._NoService("test")

    monkeypatch.setattr(oskey, "_from_service", none)
    monkeypatch.setattr(S, "os_key", True)
    oskey.forget_cached()
    S._opened.clear()
    yield tmp_path
    oskey.forget_cached()
    S._opened.clear()


def test_settings_are_encrypted_and_open_again(key_folder, monkeypatch):
    import memory.config_manager as cm

    f = key_folder / "api_keys.json"
    f.write_text(json.dumps({"gemini_api_key": "plain-old-key", "voice_name": "Puck"}), encoding="utf-8")
    monkeypatch.setattr(cm, "CONFIG_DIR", key_folder)
    monkeypatch.setattr(cm, "CONFIG_FILE", f)
    assert cm.protect_stored_secrets() is True
    raw = json.loads(f.read_text(encoding="utf-8"))
    assert raw["gemini_api_key"].startswith("aead1:") and raw["voice_name"] == "Puck"
    oskey.forget_cached()                    # the next start
    S._opened.clear()
    assert cm.load_api_keys()["gemini_api_key"] == "plain-old-key"


def test_the_key_file_is_private(key_folder):
    assert S.available() and oskey.source == "file"
    path = oskey.key_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_changed_or_foreign_values_read_empty(key_folder):
    stored = S.protect("secret")
    assert S.reveal(stored) == "secret"
    assert S.reveal(stored[:-6] + ("AAAA==" if stored[-6:] != "AAAA==" else "BBBB==")) == ""
    assert S.reveal("dpapi1:AAAA") == "" and S.reveal("aead1:AAAA") == ""


def test_settings_without_a_secret_make_no_key(key_folder):
    S.protect_tree({"voice_name": "Puck"})
    assert not oskey.key_file().exists()


def test_a_locked_keyring_leaves_values_as_they_are(key_folder, monkeypatch):
    monkeypatch.setattr(oskey, "_from_service", lambda: None)
    assert S.protect("k") == "k" and not oskey.key_file().exists()
