"""The API key wizard: a key reaches only its own service and the settings file."""
from __future__ import annotations

import json
import time

import httpx
import pytest

from core import key_wizard as W
from core import models
from memory import config_manager as cm
from plugins import api_keys

DEEPSEEK = "sk-" + "a1" * 16
GROQ = "gsk_" + "b2" * 24
ROUTER = "sk-or-v1-" + "c3" * 32
KEYS = {"deepseek": DEEPSEEK, "groq": GROQ, "openrouter": ROUTER}


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    path = tmp_path / "api_keys.json"
    monkeypatch.setattr(cm, "CONFIG_FILE", path)
    monkeypatch.setattr(cm, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(models, "KEYS_FILE", tmp_path / "cloud-keys.env")
    for name in ("DEEPSEEK_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    models.reset_cooling()
    yield path
    models.reset_cooling()


@pytest.fixture
def web(monkeypatch):
    """Answers by address; `sent` records what went where."""
    replies = {
        "https://api.deepseek.com/models": (200, {"data": [{"id": "deepseek-flash"}]}),
        "https://api.deepseek.com/user/balance": (200, {"is_available": True}),
        "https://api.groq.com/openai/v1/models": (200, {"data": [{"id": "openai/gpt-oss-120b"}]}),
        "https://openrouter.ai/api/v1/key": (200, {"data": {"limit_remaining": None}}),
    }
    sent = []

    def get(url, headers=None, timeout=None):
        sent.append((url, headers["Authorization"]))
        reply = replies[url]
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply[0], json=reply[1])

    monkeypatch.setattr(httpx, "get", get)
    get.replies, get.sent = replies, sent
    return get


@pytest.mark.parametrize("rung", list(KEYS))
def test_a_good_key_is_checked_saved_and_used(rung, web):
    assert not models.configured(rung)
    models.cool(rung, "429")
    assert W.check(rung, KEYS[rung]) == W.Result(True, "Ključ radi.")
    W.save(rung, KEYS[rung])
    assert models.configured(rung)
    assert W.stored(rung) == KEYS[rung]
    assert not models.cooling(rung)
    assert {auth for _, auth in web.sent} == {f"Bearer {KEYS[rung]}"}


@pytest.mark.parametrize("rung", list(KEYS))
def test_a_key_of_another_service_is_never_sent(rung, web):
    for other, key in KEYS.items():
        if other != rung:
            assert not W.check(rung, key).ok
    for key in ("", "sk-ant-" + "x" * 40, "sk-proj-" + "x" * 40, "ključ " * 6, "hello" * 8, KEYS[rung][:12]):
        assert not W.check(rung, key).ok
    assert web.sent == []


@pytest.mark.parametrize("reply", [
    (401, {"error": {"message": f"Your api key: {GROQ} is invalid"}}), (403, {}), (429, {}), (500, {}),
    httpx.ConnectError(f"no route {GROQ}")])
def test_a_refused_or_unreachable_check_says_why_without_the_key(web, reply):
    web.replies["https://api.groq.com/openai/v1/models"] = reply
    result = W.check("groq", GROQ)
    assert not result.ok and result.text
    assert GROQ not in result.text


def test_warnings_for_no_credit_a_missing_model_and_a_spent_limit(web):
    web.replies["https://api.deepseek.com/user/balance"] = (200, {"is_available": False})
    assert "nema kredita" in W.check("deepseek", DEEPSEEK).text
    web.replies["https://api.groq.com/openai/v1/models"] = (200, {"data": [{"id": "something-else"}]})
    assert "openai/gpt-oss-120b" in W.check("groq", GROQ).text
    web.replies["https://openrouter.ai/api/v1/key"] = (200, {"data": {"limit_remaining": 0}})
    assert "limit" in W.check("openrouter", ROUTER).text
    web.replies["https://openrouter.ai/api/v1/key"] = (200, {"data": {"is_management_key": True}})
    assert not W.check("openrouter", ROUTER).ok


def test_saving_keeps_the_other_settings(config):
    config.write_text(json.dumps({
        "gemini_api_key": "g", "cascade": {"claude": "never", "order": ["gemini", "ollama"],
                                           "extra": {"groq": {"model": "mine"}, "local": {"model": "x"}}}}),
        encoding="utf-8")
    W.save("groq", GROQ)
    W.save("deepseek", DEEPSEEK)
    data = cm.load_api_keys()
    assert data["gemini_api_key"] == "g" and data["cascade"]["claude"] == "never"
    assert data["cascade"]["extra"] == {"groq": {"model": "mine", "api_key": GROQ}, "local": {"model": "x"}}
    assert data["cascade"]["order"] == ["gemini", "groq", "deepseek", "ollama"]


def test_keys_go_to_disk_through_the_encrypting_writer(config, monkeypatch):
    from core import secretstore

    monkeypatch.setattr(secretstore, "available", lambda: True)
    monkeypatch.setattr(secretstore, "_protect", lambda raw: raw[::-1])
    for rung, key in KEYS.items():
        W.save(rung, key)
    text = config.read_text(encoding="utf-8")
    assert text.count(secretstore._PREFIX) == 3
    assert not any(key in text for key in KEYS.values())


def test_copied_keys_are_recognised_and_ordinary_text_is_not():
    for text in (*KEYS.values(), f"GROQ_API_KEY={GROQ}", f' "{ROUTER}" ', "AIza" + "x" * 35):
        assert W.looks_like_secret(text)
    for text in ("", "sk-", "Napiši mi sažetak ovog teksta", "https://console.groq.com/keys",
                 "sk-learn je biblioteka", "a = b + c"):
        assert not W.looks_like_secret(text)


def test_the_tool_gives_names_only_and_opens_the_window():
    W.save("groq", GROQ)
    said = api_keys.run({"action": "status"})
    assert "Groq" in said and "DeepSeek" in said and GROQ not in said
    opened = []

    class Player:
        def show_key_wizard(self, service):
            opened.append(service)

    api_keys.run({"action": "open", "service": "openrouter"}, player=Player())
    api_keys.run({"action": "open", "service": "nešto"}, player=Player())
    assert opened == ["openrouter", ""]
    assert "računaru" in api_keys.run({"action": "open"})


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PyQt6.QtWidgets")
    yield widgets.QApplication.instance() or widgets.QApplication([])


def _wait(app, panel):
    end = time.monotonic() + 5
    while panel._pending and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not panel._pending


def test_the_panel_saves_only_a_working_key(app, web, capsys):
    from gui.key_wizard import KeyWizardOverlay

    W.save("deepseek", DEEPSEEK)
    panel = KeyWizardOverlay()
    said = []
    panel.saved.connect(said.append)
    assert panel._service.rung == "groq"                    # the first one missing
    assert panel._input.echoMode() == panel._input.EchoMode.Password

    good = web.replies["https://api.groq.com/openai/v1/models"]
    web.replies["https://api.groq.com/openai/v1/models"] = (401, {})
    panel._input.setText(GROQ)
    panel._check()
    _wait(app, panel)
    assert W.stored("groq") == "" and said == []

    web.replies["https://api.groq.com/openai/v1/models"] = good
    app.clipboard().setText(GROQ)
    panel._check()
    _wait(app, panel)
    assert W.stored("groq") == GROQ and said == ["Groq"]
    assert panel._input.text() == "" and app.clipboard().text() == ""
    out = capsys.readouterr()
    assert GROQ not in out.out + out.err + panel._note.text()


def test_leaving_the_step_during_a_check_saves_nothing(app, web):
    from gui.key_wizard import KeyWizardOverlay

    panel = KeyWizardOverlay("groq")
    panel._input.setText(GROQ)
    panel._check()
    run = panel._run
    panel._go(2)
    panel._on_checked(run, W.Result(True, "Ključ radi."))
    app.processEvents()
    assert W.missing() == ["deepseek", "groq", "openrouter"]
