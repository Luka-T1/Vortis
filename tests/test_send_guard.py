import pytest

from actions import send_message
from core import chat_reader, outbox, send_guard


def test_tests_can_never_reach_the_real_interface(monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "1")
    assert send_guard.under_test()
    with pytest.raises(send_guard.SendBlocked):
        send_message._paste_text("zdravo")
    with pytest.raises(send_guard.SendBlocked):
        chat_reader._open_chat("Marko")
    sent, why = chat_reader.send_message_to("Marko", "zdravo")
    assert not sent and "tests" in why
    assert send_message._send_whatsapp("Marko", "zdravo").startswith("status=failed")
    assert send_message._desktop_send("Telegram", "Marko", "zdravo").startswith("status=failed")


@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_switch_is_off_unless_exactly_one(monkeypatch, tmp_path, value):
    monkeypatch.setattr(send_guard, "ENV_FILES", (tmp_path / ".env",))
    monkeypatch.setenv(send_guard.FLAG, value)
    assert send_guard.switch_reason()


def test_switch_reads_env_file(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("VORTIS_SEND_ENABLED=1\n", encoding="utf-8")
    monkeypatch.setattr(send_guard, "ENV_FILES", (env,))
    monkeypatch.delenv(send_guard.FLAG, raising=False)
    assert send_guard.switch_reason() == ""


def test_confirmed_draft_is_not_delivered_while_switch_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(send_guard, "ENV_FILES", (tmp_path / ".env",))
    monkeypatch.setenv(send_guard.FLAG, "0")
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    monkeypatch.setattr(outbox, "pause", lambda lo, hi: None)
    used = []
    monkeypatch.setattr(outbox, "_senders", {"whatsapp": lambda *a: used.append(a) or "status=done"})
    result = outbox._deliver(outbox.Draft("whatsapp", "Marko", "zdravo"))
    assert result.startswith("status=failed") and used == []


def _fake_whatsapp(monkeypatch, header):
    monkeypatch.setattr(send_guard, "ui_reason", lambda: "")
    monkeypatch.setattr(chat_reader, "_open_chat", lambda p: object())
    monkeypatch.setattr(chat_reader, "_window", lambda: None)
    rect = (0, 0, 1000, 800)
    item = {"text": header, "type": "Text", "left": 400, "top": 20, "right": 600, "bottom": 50}
    monkeypatch.setattr(chat_reader, "_collect", lambda w: ([item], rect))
    typed = []
    monkeypatch.setattr(send_message, "_paste_text", typed.append)
    monkeypatch.setattr(send_message.pyautogui, "press", lambda *a: typed.append(a))
    return typed


def test_test_mode_refuses_any_chat_but_your_own(monkeypatch):
    monkeypatch.delenv(send_guard.TEST_FLAG, raising=False)
    typed = _fake_whatsapp(monkeypatch, "Marko Sekulic")
    sent, why = chat_reader.send_message_to("Marko", "zdravo")
    assert not sent and typed == [] and "own chat" in why


def test_test_mode_types_only_into_the_self_chat(monkeypatch):
    monkeypatch.setenv(send_guard.TEST_FLAG, "1")
    typed = _fake_whatsapp(monkeypatch, "Luka (You)")
    chat_reader.send_message_to("Luka", "test")
    assert typed and typed[0] == "test"


def test_spoken_posalji_never_delivers(monkeypatch, tmp_path):
    from core import confirm, last_utterance
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    used = []
    monkeypatch.setattr(outbox, "_senders", {"whatsapp": lambda *a: used.append(a) or "status=done"})
    confirm.bind(lambda t, d: None, lambda: None)
    try:
        outbox.propose("whatsapp", "Luka", "test")
        last_utterance.record("pošalji")
        assert "CONFIRM" in outbox.answer("pošalji")
        assert used == [] and outbox.pending() is not None
    finally:
        confirm.resolve(False)
        outbox.clear()
        confirm.bind(None, None)
