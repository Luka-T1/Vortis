import pytest

from core import outbox, send_guard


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


def test_spoken_posalji_never_delivers(monkeypatch, tmp_path):
    from core import confirm, last_utterance
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    used = []
    monkeypatch.setattr(outbox, "_senders", {"instagram": lambda *a: used.append(a) or "status=done"})
    confirm.bind(lambda t, d: None, lambda: None)
    try:
        outbox.propose("instagram", "marko", "test")
        last_utterance.record("pošalji")
        assert "CONFIRM" in outbox.answer("pošalji")
        assert used == [] and outbox.pending() is not None
    finally:
        confirm.resolve(False)
        outbox.clear()
        confirm.bind(None, None)
