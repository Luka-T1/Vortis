import re
from datetime import datetime, timedelta

import psutil
import pytest

from core import agenda, attention, duet_status, notify_cache
from core.basics import answers, arithmetic, github_cache, machine, speech, wording
from core.basics.match import match

NOW = datetime(2026, 12, 15, 10, 30).astimezone()


@pytest.fixture
def pc(monkeypatch):
    state = {"cpu": 23.0, "ram": {"percent": 54.0, "used": 12.9, "total": 23.8, "free": 10.9},
             "disks": [{"name": "C", "free": 102.0, "total": 476.0, "percent": 79.0}], "heat": 51.0,
             "battery": {"percent": 80, "plugged": True, "minutes": None}, "online": True, "up": 3000}
    monkeypatch.setattr(machine, "cpu", lambda *a: state["cpu"])
    monkeypatch.setattr(machine, "memory", lambda: state["ram"])
    monkeypatch.setattr(machine, "disks", lambda: state["disks"])
    monkeypatch.setattr(machine, "temperature", lambda: state["heat"])
    monkeypatch.setattr(machine, "battery", lambda: state["battery"])
    monkeypatch.setattr(machine, "online", lambda: state["online"])
    monkeypatch.setattr(machine, "network_name", lambda: "Wi-Fi")
    monkeypatch.setattr(machine, "uptime_minutes", lambda: state["up"])
    monkeypatch.setattr(answers, "_now", lambda: NOW)
    return state


def said(text):
    return answers.answer(match(text))


def test_health_is_one_summary_with_a_verdict(pc):
    text = said("proveri sistemske parametre")
    assert text.startswith("Sistem je u redu, ser.")
    for part in ("23 %", "54 % (12,9 od 23,8 GB)", "102 od 476 GB", "51 °C", "80 %", "internet radi", "2 dana i 2 sata"):
        assert part in text


@pytest.mark.parametrize("key, value, words", [
    ("cpu", 97.0, "procesor je skoro potpuno opterećen"), ("heat", 98.0, "pregrejan"), ("online", False, "nema interneta"),
    ("battery", {"percent": 7, "plugged": False, "minutes": 12}, "baterija je skoro prazna"),
    ("disks", [{"name": "C", "free": 4.0, "total": 476.0, "percent": 99.0}], "malo mesta"),
])
def test_health_warns_about_what_is_wrong(pc, key, value, words):
    pc[key] = value
    text = said("proveri sistemske parametre")
    assert text.startswith("Pažnja, ser:") and words in text


def test_a_machine_without_a_sensor_says_so(pc):
    pc["heat"], pc["battery"] = None, None
    assert "ne daje temperaturu" in said("kolika je temperatura procesora")
    assert "temperaturu procesora računar ne daje" in said("proveri sistemske parametre")
    assert "nema bateriju" in said("koliko je puna baterija")


def test_real_readings_are_real():
    assert abs(machine.memory()["percent"] - psutil.virtual_memory().percent) < 5
    assert abs(machine.process_count() - len(psutil.pids())) < 40
    assert machine.disks() and machine.version()["commit"]


@pytest.mark.parametrize("n, words", [(1, "1 minut"), (2, "2 minuta"), (5, "5 minuta"), (60, "1 sat"), (125, "2 sata i 5 minuta"),
                                      (21 * 60, "21 sat"), (12 * 60, "12 sati"), (3000, "2 dana i 2 sata")])
def test_numbers_agree_with_nouns(n, words):
    assert wording.duration(n) == words


def test_the_calendar(pc):
    assert said("koliko je sati") == "Sada je 10:30, ser."
    assert said("koji je danas datum") == "Danas je utorak, 15. decembar 2026."
    assert "sreda, 16. decembar" in said("koji je dan sutra")
    assert said("koliko dana ima do nove godine") == "Do Nove godine je ostalo 17 dana, ser."


def entry(events=(), todo=()):
    return {"events": [{"title": t, "start": s.isoformat()} for t, s in events], "todoist_due": list(todo)}


def test_agenda_says_what_is_there_and_what_is_not_known(pc, monkeypatch):
    days = {NOW.date(): entry([("Predavanje", NOW.replace(hour=12, minute=15))],
                              [{"title": "A", "overdue": True}, {"title": "B"}, {"title": "C"}])}
    monkeypatch.setattr(agenda, "load", lambda day: days.get(day))
    today = said("šta imam danas")
    assert "1 događaj: Predavanje u 12:15" in today and "su 3 zadatka, od toga 1 kasni" in today
    assert "nemate ništa u agendi" in said("šta imam sutra") and "još nema podataka" in said("šta imam sutra")


def test_the_next_event_is_the_first_one_still_ahead(pc, monkeypatch):
    rows = {"a": entry([("Prošlo", NOW - timedelta(hours=1)), ("Kolokvijum", NOW + timedelta(days=2))]),
            "b": entry([("Kasnije", NOW + timedelta(days=5))])}
    monkeypatch.setattr(agenda, "_read", lambda: {"days": rows})
    assert "Kolokvijum" in said("šta mi je sledeće") and "prekosutra" in said("šta mi je sledeće")
    monkeypatch.setattr(agenda, "_read", lambda: {"days": {}})
    assert "nijedan sledeći" in said("šta mi je sledeće")


def test_notifications_tell_apart_none_and_no_access(pc, monkeypatch):
    monkeypatch.setattr(notify_cache, "recent", lambda n: [])
    monkeypatch.setattr(notify_cache, "check_access", lambda: "allowed")
    assert "Nemate novih" in said("imam li novih obaveštenja")
    monkeypatch.setattr(notify_cache, "check_access", lambda: "denied")
    assert said("imam li novih obaveštenja") == notify_cache.DENIED


def test_github_answers_from_memory_and_tells_its_age(pc, monkeypatch):
    rows = [{"kind": "CI", "repo": "ja/x", "when": NOW - timedelta(hours=2)}]
    monkeypatch.setattr(github_cache, "items", lambda *a: (rows, NOW - timedelta(minutes=45)))
    text = said("ima li nečeg novog na gitu")
    assert "1 stavka" in text and "ja/x" in text and "stari 45 minuta" in text
    monkeypatch.setattr(github_cache, "items", lambda *a: (None, None))
    assert "nije dostupan" in said("ima li nečeg novog na gitu")


def test_replies_do_not_wait_for_the_network(pc, monkeypatch):
    seen = []
    monkeypatch.setattr(github_cache, "items", lambda *a: (None, None))
    monkeypatch.setattr(attention, "gather", lambda now, github=None: seen.append(github) or [])
    assert "nisam proverio" in said("šta traži moj odgovor") and seen == [[]]


def test_the_link_to_duet(pc, monkeypatch):
    monkeypatch.setattr(duet_status, "last_answer", lambda: NOW - timedelta(minutes=10))
    assert "u 10:20" in said("da li Duet radi") and "Veza radi" in said("da li Duet radi")
    monkeypatch.setattr(duet_status, "last_answer", lambda: NOW - timedelta(hours=3))
    assert "možda ne radi" in said("da li Duet radi")


def test_small_sums():
    assert arithmetic.solve("koliko je 17 puta 24") == "17 puta 24 je 408"
    assert arithmetic.solve("koliko je 5 podeljeno sa 0") is None or "nul" in arithmetic.solve("koliko je 5 podeljeno sa 0")
    assert arithmetic.solve("koliko je sati") is None


def test_every_reader_belongs_to_a_known_question():
    assert callable(answers.READERS["health"]) and set(answers.TOOLS) == {"open_app", "self_test", "basic_test"}
    with pytest.raises(ValueError):
        answers.answer(match("otvori Notepad"))


def test_local_speech_is_cut_into_short_slices():
    assert [len(p) for p in speech.slices(b"0" * 5000)] == [2400, 2400, 200]


def test_no_answer_uses_english_or_leaves_a_placeholder(pc):
    for text in ("proveri sistemske parametre", "koliko je sati", "koliko je opterećen procesor", "da li je laptop na punjaču"):
        assert not re.search(r"\b(?:CPU|None|nan|the|is)\b", said(text))
