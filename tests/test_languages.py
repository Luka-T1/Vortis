import pytest

from core import i18n, session_rules as sr, speech_languages as sl
from plugins import session_rules as plugin


@pytest.fixture(autouse=True)
def _tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "PATH", tmp_path / "rules.json")
    monkeypatch.setattr(sr, "_listeners", [])
    saved = {}
    monkeypatch.setattr("memory.config_manager.load_api_keys", lambda: dict(saved))
    monkeypatch.setattr("memory.config_manager.update_config", lambda **f: saved.update(f))
    return saved


def test_names_and_codes():
    assert sl.from_name("Serbian") == "sr" and sl.from_name("srpski") == "sr"
    assert sl.from_name("German") == "de" and sl.from_name("de-DE") == "de"
    assert sl.english_name("tr") == "Turkish"
    assert sl.gemini_locale("Serbian") == "sr-RS"
    assert sl.gemini_locale("German") == "de-DE"
    assert sl.gemini_locale("Klingon") == ""


def test_english_default_unchanged():
    assert sr.language() == "English"
    assert sr.speech_code() == "" and sr.lang_line() == ""


def test_i18n_falls_back():
    assert i18n.t("confirm.send_email", to="Ana") == "Send an email to Ana"
    assert i18n.t("no.such.key") == "no.such.key"
    assert i18n.english_name("sr") == "Serbian"


def test_permanent_language_by_voice(_tmp):
    out = plugin.run({"action": "language", "language": "sr", "permanent": True})
    assert "Serbian" in out and _tmp["language"] == "Serbian"
    assert sr.is_serbian() and sr.speech_code() == "sr-RS"
    assert "Serbian Latin" in sr.lang_line()
    plugin.run({"action": "language", "language": "English", "permanent": True})
    assert _tmp["language"] == "" and sr.language() == "English"


def test_session_language_german():
    plugin.run({"action": "language", "language": "German"})
    assert sr.language() == "German" and sr.speech_code() == "de-DE"
