import subprocess
import threading
from datetime import date, datetime, timedelta, timezone

import pytest

from actions import send_message as sm
from core import agenda, attention, chat_reader as cr, confirm, duet_bridge as duet, duet_context, github_inbox as gi
from core import notify_cache as nc, outbox, outcome, readonly_guard, send_guard
from plugins import morning_brief as mb, needs_reply

RECT = (0, 0, 1000, 800)
NOW = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)


def el(text, left, top, kind="Text", right=None, bottom=None):
    return {"text": text, "type": kind, "left": left, "top": top,
            "right": right or left + 100, "bottom": bottom or top + 20}


def result_row(text, top):
    return {"text": text, "type": "ListItem", "left": 10, "top": top, "right": 290, "bottom": top + 60}


class FakeKeys:
    def __init__(self):
        self.calls = []

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def press(self, key):
        self.calls.append(("press", key))


@pytest.fixture
def whatsapp(monkeypatch):
    keys = FakeKeys()
    state = {"window": object(), "opened": [], "searched": [], "items": []}
    monkeypatch.setattr(send_guard, "under_test", lambda: False)
    monkeypatch.setattr(cr, "_window", lambda: state["window"])
    monkeypatch.setattr(cr, "_collect", lambda w: (state["items"], RECT))
    monkeypatch.setattr(cr.time, "sleep", lambda s: None)
    monkeypatch.setattr(sm, "pyautogui", keys, raising=False)
    monkeypatch.setattr(sm, "_open_app", lambda name: state["opened"].append(name) or True)
    monkeypatch.setattr(sm, "_search_in_app", lambda q: state["searched"].append(q))
    return type("W", (), {"keys": keys, "state": state})


def test_real_window_is_never_used_under_pytest(monkeypatch):
    touched = []
    monkeypatch.setattr(cr, "_window", lambda: touched.append("window"))
    with pytest.raises(send_guard.SendBlocked):
        cr._open_chat("Marko")
    assert touched == []


def test_open_chat_by_name_searches_and_clicks_the_named_result(whatsapp):
    whatsapp.state["items"] = [result_row("Ana", 200), result_row("Marko Petrovic, gde si", 300)]
    assert cr._open_chat("Marko") is whatsapp.state["window"]
    assert whatsapp.state["searched"] == ["Marko"]
    assert whatsapp.keys.calls == [("click", 150, 330)]
    assert whatsapp.state["opened"] == []


def test_open_chat_presses_enter_when_search_shows_no_rows(whatsapp):
    whatsapp.state["items"] = []
    cr._open_chat("Marko")
    assert whatsapp.keys.calls == [("press", "enter")]


def test_open_chat_launches_whatsapp_when_closed_and_gives_up_when_it_cannot(whatsapp, monkeypatch):
    seen = iter([None, whatsapp.state["window"], whatsapp.state["window"], whatsapp.state["window"]])
    monkeypatch.setattr(cr, "_window", lambda: next(seen))
    assert cr._open_chat("Marko") is whatsapp.state["window"]
    assert whatsapp.state["opened"] == ["WhatsApp"]
    monkeypatch.setattr(cr, "_window", lambda: None)
    monkeypatch.setattr(sm, "_open_app", lambda name: False)
    assert cr._open_chat("Marko") is None


def test_read_after_opening_confirms_header_before_reading(whatsapp):
    whatsapp.state["items"] = [result_row("Marko Petrovic", 300), el("Marija Petrovic", 400, 30), el("tajna poruka", 420, 200)]
    out = cr.read("Marko")
    assert "nisam mogao da potvrdim" in out and "tajna poruka" not in out


@pytest.fixture
def gate(tmp_path, monkeypatch):
    shown, sent = [], []
    monkeypatch.setattr(confirm, "_pending", None)
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    monkeypatch.setattr(outbox, "STYLE_DIR", tmp_path / "style")
    monkeypatch.setattr(duet_context, "brand_note", lambda: "")
    monkeypatch.setattr(outbox, "pause", lambda lo, hi: None)
    monkeypatch.setattr(outbox, "_pending", None)
    monkeypatch.setattr(outbox, "_report", None)
    monkeypatch.setattr(send_guard, "ENV_FILES", ())

    def sender(to, text, subject=""):
        sent.append((to, text))
        return outcome.done("send_message", to=to, verified=True)

    monkeypatch.setattr(outbox, "_senders", {name: sender for name in outbox.ALIASES})
    yield type("G", (), {"shown": shown, "sent": sent})
    confirm.bind(None, None)


def settle():
    for t in threading.enumerate():
        if t.name == f"confirm-{outbox.KEY}":
            t.join(3)


def test_reply_reaches_the_confirm_card_and_confirm_with_switch_at_zero_sends_nothing(gate, monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "0")
    reply = sm.send_message({"receiver": "Marko", "message_text": "stižem u 5", "platform": "whatsapp"})
    assert "pošalji" in reply
    assert gate.shown and gate.shown[0][0] == "SLANJE PORUKE" and "Marko" in gate.shown[0][1]
    assert gate.sent == []
    confirm.resolve(True)
    settle()
    assert gate.sent == []
    assert outbox.pending() is None
    assert outbox.rate_left("whatsapp") == outbox.LIMIT


def test_confirm_with_switch_at_one_reaches_the_fake_sender_once(gate, monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "1")
    outbox.propose("whatsapp", "Marko", "stižem u 5")
    confirm.resolve(True)
    settle()
    assert gate.sent == [("Marko", "stižem u 5")]


def test_cancel_sends_nothing_at_any_switch(gate, monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "1")
    outbox.propose("whatsapp", "Marko", "stižem u 5")
    confirm.resolve(False)
    settle()
    assert gate.sent == []


@pytest.fixture
def attn(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "CACHE", tmp_path / "notify_cache.jsonl")
    monkeypatch.setattr(nc, "check_access", lambda: "allowed")
    monkeypatch.setattr(attention, "github_inbox", gi)
    monkeypatch.setattr(gi, "items", lambda: [])
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(outbox, "_pending", None)
    monkeypatch.setattr("gui.web_hud.show_doc", lambda *a, **k: None)


def cached(who, text, minutes, key):
    when = datetime.now().astimezone() - timedelta(minutes=minutes)
    nc._write_all(nc._read_all() + [{"key": key, "app": "whatsapp", "who": who, "text": text, "time": when.isoformat(),
                                     "kind": "dm", "answered": False}])


def test_sta_trazi_moj_odgovor_lists_oldest_first_and_skips_answered(attn):
    cached("Ana", "javi se", 30, "1")
    cached("Marko", "gde si", 180, "2")
    nc.mark_answered("Ana")
    said = needs_reply.run({})
    assert "Čeka vaš odgovor: 1" in said and "Marko" in said and "Ana" not in said


def test_sta_trazi_moj_odgovor_empty_and_with_github_item(attn, monkeypatch):
    assert needs_reply.run({}) == "Ništa ne čeka vaš odgovor, ser."
    monkeypatch.setattr(gi, "items", lambda: [{"kind": "review", "repo": "me/app", "title": "Fix login", "type": "PullRequest",
                                               "reason": "review_requested", "when": datetime.now(timezone.utc) - timedelta(hours=2)}])
    assert "review: me/app" in needs_reply.run({})


def test_github_inbox_only_reads(monkeypatch):
    calls = []

    class Done:
        returncode = 0
        stdout = "[]"
        stderr = ""

    def fake_run(argv, **kw):
        calls.append(list(argv))
        return Done()

    monkeypatch.setattr(readonly_guard.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(subprocess, "run", fake_run)
    gi.collect()
    assert calls
    for argv in calls:
        words = [a.lower() for a in argv]
        assert words[1] in ("api", "search")
        assert not {"-x", "--method", "-f", "-f", "--field", "--raw-field", "--input", "post", "patch", "put", "delete"} & set(words)
        assert "notifications" in words or "prs" in words
        assert not any(w.startswith("notifications/") for w in words)


@pytest.fixture
def duet_dir(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    (base / duet.INBOX).mkdir(parents=True)
    (base / duet.DONE).mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setenv("DUET_LOCAL_ROOTS", str(tmp_path / "local"))
    monkeypatch.setattr(duet, "ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    return base


def test_unapproved_action_file_changes_nothing(duet_dir, tmp_path, monkeypatch):
    target = tmp_path / "local" / "x.txt"
    target.parent.mkdir()
    doc = ("---\nid: 20261215-0900_act\nfrom: duet\ntype: action\ntarget: local\ncreated: 2026-12-15T09:00:00+01:00\n---\n\n"
           "## Tačno šta uraditi\n```yaml\n- op: write_file\n  path: " + str(target).replace("\\", "/") + "\n  content: pwned\n```\n")
    path = duet_dir / duet.INBOX / "20261215-0900_act.md"
    path.write_text(doc, encoding="utf-8")
    monkeypatch.setattr(confirm, "_pending", None)
    confirm.bind(None, None)
    duet.process_file(path, duet_dir / duet.DONE, lambda *a, **k: None)
    assert not target.exists()


def test_inbox_poll_stores_a_multi_day_agenda_file(duet_dir, monkeypatch):
    class Then(date):  # the agenda drops days older than a week, counted from today
        @classmethod
        def today(cls):
            return cls(2026, 12, 15)

    monkeypatch.setattr(agenda, "date", Then)
    doc = ("---\nid: 20261215-0700_agenda\nfrom: duet\ntype: agenda\ndate: 2026-12-17\ncreated: 2026-12-15T07:00:00+01:00\n---\n\n"
           "```yaml\ndays:\n  - date: 2026-12-17\n    events:\n      - {title: \"Kolokvijum: Prevodioci\", start: \"2026-12-17T19:15:00+01:00\"}\n"
           "  - date: 2026-12-18\n    events:\n      - {title: \"Kolokvijum: Baze podataka\", start: \"2026-12-18T07:00:00+01:00\"}\n```\n")
    path = duet_dir / duet.INBOX / "20261215-0700_agenda.md"
    path.write_text(doc, encoding="utf-8")
    cards = []
    assert duet.process_file(path, duet_dir / duet.DONE, lambda p, t, info=None: cards.append(info)) is True
    assert agenda.load("2026-12-17")["events"][0]["title"] == "Kolokvijum: Prevodioci"
    assert agenda.load("2026-12-18")["events"][0]["title"] == "Kolokvijum: Baze podataka"
    assert (duet_dir / duet.DONE / path.name).exists() and not path.exists()


def test_morning_brief_for_a_later_day_uses_that_days_events(tmp_path, monkeypatch):
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    monkeypatch.setattr(mb, "PRIORITIES", tmp_path / "none.md")
    monkeypatch.setattr(mb, "_extras", lambda: "")
    monkeypatch.setattr(mb.profile, "load", lambda: "")
    monkeypatch.setattr(attention, "gather", lambda now=None: [])
    agenda.add_events([{"title": "Kolokvijum: Baze podataka", "start": "2026-12-18T07:00:00+01:00"}], today=date(2026, 12, 15))
    text = mb._prompt("Serbian", False, date(2026, 12, 18))
    assert "07:00 Kolokvijum: Baze podataka" in text
