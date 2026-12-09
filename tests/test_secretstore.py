"""API keys are encrypted at rest (DPAPI on Windows), opened on read, and a
plain key from an older version keeps working and is upgraded on write."""
from __future__ import annotations

import json
import sys

import pytest

from core import secretstore as S

win = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")


def test_secret_names():
    for k in ("gemini_api_key", "api_key", "TELEGRAM_BOT_TOKEN", "bot_token", "client_secret", "password"):
        assert S.is_secret_name(k), k
    for k in ("camera_index", "push_to_talk_key", "hotkey", "max_tokens", "model", "key_env"):
        assert not S.is_secret_name(k), k


@win
def test_round_trip_and_idempotent():
    stored = S.protect("AIza-secret-value")
    assert S.is_protected(stored) and "secret" not in stored
    assert S.protect(stored) == stored
    assert S.reveal(stored) == "AIza-secret-value"
    assert S.reveal("plain") == "plain" and S.protect("") == ""


@win
def test_a_value_that_does_not_open_reads_empty():
    assert S.reveal("dpapi1:AAAA") == ""
    assert S.reveal("dpapi1:not base64!") == ""


@win
def test_trees_protect_only_secrets_and_reveal_everything():
    data = {"gemini_api_key": "k1", "camera_index": 2, "voice_name": "Charon",
            "providers": {"llm": {"openai": {"api_key": "k2", "model": "m"}}},
            "plugin_config": {"telegram_remote": {"bot_token": "t1"}}}
    stored = S.protect_tree(data)
    assert stored is not data and data["gemini_api_key"] == "k1"
    assert S.is_protected(stored["gemini_api_key"])
    assert S.is_protected(stored["providers"]["llm"]["openai"]["api_key"])
    assert S.is_protected(stored["plugin_config"]["telegram_remote"]["bot_token"])
    assert stored["providers"]["llm"]["openai"]["model"] == "m" and stored["camera_index"] == 2
    assert S.protect_tree(stored) is stored
    assert S.reveal_tree(stored) == data
    assert S.reveal_tree(data) is data


def test_non_windows_keeps_plain_values(monkeypatch):
    monkeypatch.setattr(S, "available", lambda: False)
    data = {"gemini_api_key": "k1"}
    assert S.protect_tree(data) is data and S.protect("k1") == "k1"


@win
def test_config_manager_encrypts_on_disk_and_opens_on_read(tmp_path, monkeypatch):
    import memory.config_manager as cm
    f = tmp_path / "api_keys.json"
    f.write_text(json.dumps({"gemini_api_key": "plain-old-key", "voice_name": "Puck"}), encoding="utf-8")
    monkeypatch.setattr(cm, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cm, "CONFIG_FILE", f)
    assert cm.load_api_keys()["gemini_api_key"] == "plain-old-key"      # older plain file still works
    assert cm.protect_stored_secrets() is True
    raw = json.loads(f.read_text(encoding="utf-8"))
    assert S.is_protected(raw["gemini_api_key"]) and raw["voice_name"] == "Puck"
    assert "plain-old-key" not in f.read_text(encoding="utf-8")
    assert cm.load_api_keys()["gemini_api_key"] == "plain-old-key"
    assert cm.protect_stored_secrets() is False
    cm.update_config(camera_index=1)                                     # another setter keeps it encrypted
    raw = json.loads(f.read_text(encoding="utf-8"))
    assert S.is_protected(raw["gemini_api_key"]) and raw["camera_index"] == 1
    cm.save_api_keys("new-key")
    assert S.is_protected(json.loads(f.read_text(encoding="utf-8"))["gemini_api_key"])
    assert cm.get_gemini_key() == "new-key"
