import os

import pytest

from core import confirm, duet_bridge as duet, last_utterance, outbox, outcome, send_guard


def user_says(text):
    last_utterance.record(text)
    return outbox.answer(text)


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    sent = []
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(outbox, "_pending", None)
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(send_guard, "recipient_reason", lambda platform, to: "")  # the rule has its own tests
    monkeypatch.setattr(outbox, "STYLE_DIR", tmp_path / "style")
    monkeypatch.setattr(outbox, "_senders", {
        "whatsapp": lambda to, text, subject="": sent.append((to, text)) or outcome.done("send_message")})
    shown = []
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    yield type("B", (), {"base": base, "sent": sent, "shown": shown})
    confirm.bind(None, None)


def drop(base, name, meta, body="", age=60):
    folder = base / duet.INBOX
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(duet.build_document(meta, body), encoding="utf-8")
    stamp = path.stat().st_mtime - age
    os.utime(path, (stamp, stamp))
    return path


def draft_meta(**over):
    meta = {"id": "d1", "from": "duet", "type": "message_draft", "platform": "whatsapp",
            "to": "Marko", "text": "Vidimo se sutra u 10"}
    meta.update(over)
    return meta


def test_message_draft_creates_a_pending_confirmation_and_sends_nothing(bridge):
    drop(bridge.base, "20261212-1600_d1.md", draft_meta())
    seen = []
    assert duet.poll_once(notify=lambda p, t, info: seen.append(info)) == 1
    assert bridge.sent == []
    assert confirm.pending_key() == outbox.KEY
    assert outbox.pending().text == "Vidimo se sutra u 10"
    assert "Marko" in bridge.shown[-1][1] and "WhatsApp" in bridge.shown[-1][1]
    assert seen[0]["type"] == "message_draft" and "pošalji" in seen[0]["speak"]
    assert (bridge.base / duet.DONE / "20261212-1600_d1.md").exists()


def test_a_duet_draft_only_goes_out_after_the_users_confirm_click(bridge):
    drop(bridge.base, "20261212-1600_d1.md", draft_meta())
    duet.poll_once()
    outbox.answer("ne šalji")
    assert bridge.sent == []
    drop(bridge.base, "20261212-1601_d2.md", draft_meta(id="d2"))
    duet.poll_once()
    confirm.resolve(True)
    for t in __import__("threading").enumerate():
        if t.name == f"confirm-{outbox.KEY}":
            t.join(2)
    assert bridge.sent == [("Marko", "Vidimo se sutra u 10")]


def test_text_may_come_from_the_body_and_bulk_is_refused(bridge):
    drop(bridge.base, "20261212-1600_d1.md", draft_meta(text=None), body="Tekst iz tela")
    duet.poll_once()
    assert outbox.pending().text == "Tekst iz tela"
    outbox.answer("ne šalji")
    drop(bridge.base, "20261212-1601_d2.md", draft_meta(id="d2", to="Marko, Ana"))
    seen = []
    duet.poll_once(notify=lambda p, t, info: seen.append(info))
    assert outbox.pending() is None and bridge.sent == []
    assert "nije prikazan" in seen[0]["title"]


def test_a_draft_waits_while_another_is_on_screen(bridge):
    drop(bridge.base, "20261212-1600_d1.md", draft_meta())
    duet.poll_once()
    drop(bridge.base, "20261212-1601_d2.md", draft_meta(id="d2", text="Druga"))
    assert duet.poll_once() == 0
    assert (bridge.base / duet.INBOX / "20261212-1601_d2.md").exists()
    assert outbox.pending().text == "Vidimo se sutra u 10"


def test_a_draft_without_recipient_is_skipped(bridge):
    drop(bridge.base, "20261212-1600_d1.md", draft_meta(to=None))
    assert duet.poll_once() == 0
    assert outbox.pending() is None and bridge.sent == []
