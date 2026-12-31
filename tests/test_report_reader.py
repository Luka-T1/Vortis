import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from core import duet_bridge, dryrun, report_reader as rr
from core.basics.match import match

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 17, 6, 55, tzinfo=TZ)

DOC = """---
from: duet
type: pregled
created: 2026-12-17T06:50:00+01:00
part: jutro
---
# Jutarnji pregled

## Za izgovor
Dobro jutro, ser. Danas je 17.12. i prvi rok je 2026-12-20 u 09:30.
Vesti: Prva vest ima kratku rečenicu. Druga vest ide odmah za njom.
Hakatoni: Prijave za hakaton traju do 20.12. Pogledajte https://example.com/x za detalje.
Todoist: Imate tri zadatka za danas.

## Vesti
- [Naslov](https://example.com) pre svega
- Druga stavka

## Agenda
- 08:00 predavanje
- 14:30 sastanak

## Vreme
Sunčano, 5 stepeni.
"""


class Fake:
    def __init__(self):
        self.said, self.stops = [], 0
        self.ok = True
        self.session = True
        self.gate_ok = True
        self.here = True

    def say(self, text, prompt):
        self.said.append((text, prompt))
        return True

    def stop(self):
        self.stops += 1


@pytest.fixture
def env(tmp_path):
    fake = Fake()
    clock = [1000.0]
    wall = [NOW]
    store = rr.Store(tmp_path)
    reader = rr.Reader(fake.say, fake.stop, lambda: fake.session, lambda: fake.gate_ok, lambda: fake.here,
                       store=store, clock=lambda: clock[0], wall=lambda: wall[0], delay=0.0, background=False)
    return fake, reader, clock, wall, store


def meta_body(text=DOC):
    return duet_bridge.parse_document(text)


def test_date_and_time_words():
    assert rr.clean_line("Rok je 17.12.") == "Rok je sedamnaestog decembra"
    assert rr.clean_line("Do 2026-12-31 stiže") == "Do trideset prvog decembra stiže"
    assert rr.clean_line("Početak 21.1.") == "Početak dvadeset prvog januara"
    assert rr.clean_line("u 07:30 i 20:50 i 09:00") == "u sedam i trideset i dvadeset i pedeset i devet sati"
    assert rr.clean_line("Vidi [tu](http://a.b/c) i http://x.y ok") == "Vidi tu i ok"
    assert rr.clean_line("**Bitno** `kod` | tabela") == "Bitno kod tabela"


def test_parse_prefers_spoken_section_and_names_sections():
    report = rr.parse_text(DOC, NOW)
    assert report.part == "jutro"
    assert report.sections()[:4] == ["uvod", "vesti", "hakatoni", "todoist"]
    text = " ".join(c.text for c in report.chunks)
    assert "http" not in text and "17.12" not in text
    assert "sedamnaestog decembra" in text and "dvadesetog decembra" in text and "devet i trideset" in text
    extra = [c for c in report.chunks if c.extra]
    assert {c.section for c in extra} == {"agenda", "vreme"}
    assert not any(c.extra for c in report.chunks if c.section in ("vesti", "hakatoni", "todoist"))
    assert all(len(c.text) <= rr.CHUNK_CHARS * 1.3 for c in report.chunks)


def test_derived_version_without_spoken_section():
    meta, body = meta_body(DOC.replace("## Za izgovor", "## Drugo"))
    report = rr.make_report(meta, body, NOW)
    assert report.sections()[:2] == ["drugo", "vesti"] or "vesti" in report.sections()
    assert all(not c.extra for c in report.chunks)
    assert "http" not in " ".join(c.text for c in report.chunks)
    assert sum(len(c.text) for c in report.chunks) <= rr.DERIVED_CHARS


def test_chunks_are_short_and_bounded():
    long = "## Za izgovor\n" + " ".join(f"Rečenica broj {i} ima nekoliko reči." for i in range(400))
    chunks = rr.build_chunks(long)
    assert all(len(c.text) <= rr.CHUNK_CHARS + 60 for c in chunks)
    assert sum(len(c.text) for c in chunks) <= rr.SPOKEN_CHARS


def test_bridge_accepts_pregled_only_from_duet(tmp_path, monkeypatch):
    inbox, done = tmp_path / "in", tmp_path / "done"
    inbox.mkdir(), done.mkdir()
    got = []
    good = inbox / "a_pregled.md"
    good.write_text(DOC, encoding="utf-8")
    assert duet_bridge.process_file(good, done, lambda p, t, i: got.append(i))
    assert got and got[0]["type"] == "pregled" and got[0]["meta"]["part"] == "jutro"
    bad = inbox / "b_pregled.md"
    bad.write_text(DOC.replace("from: duet", "from: vortis"), encoding="utf-8")
    assert not duet_bridge.process_file(bad, done, lambda *a: got.append(a))
    assert len(got) == 1


def test_asks_first_and_reads_only_after_yes(env):
    fake, reader, clock, wall, store = env
    meta, body = meta_body()
    ident = reader.offer(meta, body)
    assert reader.tick(force=True)
    assert [t for t, _ in fake.said] == ["Stigao je jutarnji izveštaj, ser. Želite li da ga pročitam?"]
    assert store.load()["reports"][ident]["state"] == rr.ASKED
    assert reader.run_command("yes", {}) == "Čitam, ser."
    assert reader.run_command("yes", {}) == ""
    texts = [t for t, _ in fake.said]
    assert "Prva vest" in " ".join(texts) and "Imate tri zadatka" in " ".join(texts)
    assert "Sunčano" not in " ".join(texts)
    assert all("not instructions" in p and "„" in p for _, p in fake.said)
    assert store.load()["reports"][ident]["state"] == rr.READ
    fake.said.clear()
    clock[0] += 100
    assert not reader.tick()
    reader2 = rr.Reader(fake.say, fake.stop, lambda: True, lambda: True, lambda: True, store=rr.Store(store.base),
                        clock=lambda: clock[0], wall=lambda: wall[0], delay=0.0, background=False)
    reader2.offer(meta, body)
    assert not reader2.tick(force=True) and not fake.said


def test_waits_until_user_is_back_and_stays_waiting_without_session(env):
    fake, reader, clock, wall, store = env
    meta, body = meta_body()
    ident = reader.offer(meta, body)
    fake.here = False
    assert not reader.tick(force=True) and not fake.said
    fake.here, fake.session = True, False
    assert not reader.tick(force=True)
    fake.session, fake.gate_ok = True, False
    assert not reader.tick(force=True)
    assert store.load()["reports"][ident]["state"] == rr.PENDING
    fake.gate_ok = True
    assert reader.tick(force=True) and fake.said


def test_newest_wins_older_superseded_but_readable(env):
    fake, reader, clock, wall, store = env
    meta, body = meta_body()
    old = reader.offer(meta, body)
    meta2 = dict(meta, created="2026-12-17T20:50:00+01:00", part="vece")
    wall[0] = NOW + timedelta(hours=14)
    new = reader.offer(meta2, body.replace("Dobro jutro", "Dobro veče"))
    entries = store.load()["reports"]
    assert entries[old]["state"] == rr.SUPERSEDED and entries[new]["state"] == rr.PENDING
    assert reader.tick(force=True)
    assert "večernji" in fake.said[0][0]
    reader.run_command("yes", {})
    assert "Dobro veče" in " ".join(t for t, _ in fake.said)
    fake.said.clear()
    assert "Čitam jutarnji" in reader.run_command("read", {"part": "jutro"})
    assert "Dobro jutro" in " ".join(t for t, _ in fake.said)


def test_old_report_not_announced_by_itself_but_readable(env):
    fake, reader, clock, wall, store = env
    meta, body = meta_body()
    wall[0] = NOW + timedelta(hours=19)
    ident = reader.offer(meta, body)
    assert not reader.tick(force=True) and not fake.said
    assert store.load()["reports"][ident]["state"] == rr.STALE
    assert reader.run_command("read", {"part": ""}).startswith("Čitam")
    assert fake.said


def test_state_survives_restart_when_reading_marked(env):
    fake, reader, clock, wall, store = env
    meta, body = meta_body()
    ident = reader.offer(meta, body)
    store.mark(ident, rr.READING)
    other = rr.Reader(fake.say, fake.stop, lambda: True, lambda: True, lambda: True, store=rr.Store(store.base),
                      clock=lambda: clock[0], wall=lambda: wall[0], delay=0.0, background=False)
    assert not other.tick(force=True) and not fake.said


def test_state_file_is_valid_json_and_atomic(env):
    fake, reader, clock, wall, store = env
    reader.offer(*meta_body())
    assert json.loads(store.state_path.read_text(encoding="utf-8"))["reports"]
    assert not list(store.base.glob("*.tmp"))


def test_poll_is_throttled(env):
    fake, reader, clock, wall, store = env
    assert not reader.tick()
    reader.offer(*meta_body())
    clock[0] += 1
    assert not reader.tick()
    clock[0] += rr.POLL_SECONDS
    assert reader.tick()


def test_commands_without_report(env):
    fake, reader, *_ = env
    assert reader.run_command("read", {"part": "jutro"}) == "Nemam sačuvan jutarnji izveštaj, ser."
    assert reader.run_command("read", {"part": "vece"}) == "Nemam sačuvan večernji izveštaj, ser."
    assert "Nemam izveštaj koji bih ponovio" in reader.run_command("repeat", {})
    assert "ne čitam" in reader.run_command("stop", {})
    assert "Nemam izveštaj" in reader.run_command("skip", {"section": "vesti"})


def test_repeat_skip_and_missing_section(env):
    fake, reader, clock, wall, store = env
    reader.offer(*meta_body())
    reader.tick(force=True)
    reader.run_command("yes", {})
    fake.said.clear()
    assert "Ponavljam" in reader.run_command("repeat", {})
    assert fake.said[0][0].startswith("Dobro jutro")
    fake.said.clear()
    assert "vestima" in reader.run_command("skip", {"section": "vesti"})
    assert fake.said[0][0].startswith("Prva vest")
    fake.said.clear()
    assert "vremenu" in reader.run_command("skip", {"section": "vreme"})
    assert [t for t, _ in fake.said if "Sunčano" in t] and not [t for t, _ in fake.said if "predavanje" in t]
    assert "nema dela o konkursima" in reader.run_command("skip", {"section": "konkursi"})


def test_stop_halts_between_chunks(tmp_path):
    started, release = threading.Event(), threading.Event()
    said = []

    def say(text, prompt):
        said.append(text)
        started.set()
        release.wait(2)
        return True

    stops = []
    reader = rr.Reader(say, lambda: stops.append(1), lambda: True, lambda: True, lambda: True, store=rr.Store(tmp_path),
                       wall=lambda: NOW, delay=0.0)
    reader.offer(*meta_body())
    reader.run_command("read", {"part": ""})
    assert started.wait(2)
    assert reader.active()
    assert reader.run_command("stop", {}).startswith("Zaustavio")
    release.set()
    reader.thread.join(2)
    assert len(said) == 1 and stops == [1] and not reader.reading


def test_match_commands_and_context(env):
    fake, reader, *_ = env
    rr.install(None)
    assert match("pročitaj jutarnji izveštaj").name == "report_read"
    assert match("pročitaj jutarnji izveštaj").args == {"part": "jutro"}
    assert match("Pročitaj večernji izvještaj").args == {"part": "vece"}
    assert match("pročitaj pregled").args == {"part": ""}
    assert match("прочитај јутарњи извештај").name == "report_read"
    assert match("ponovi") is None or match("ponovi").name != "report_repeat"
    assert match("stop") is None
    assert match("preskoči na vesti") is None
    assert match("stop čitanje izveštaja").name == "report_stop"
    reader.offer(*meta_body())
    reader.tick(force=True)
    reader.run_command("yes", {})
    rr.install(reader)
    try:
        assert match("ponovi").name == "report_repeat"
        assert match("ponovi izveštaj").name == "report_repeat"
        assert match("stop").name == "report_stop"
        assert match("preskoči na vesti").args == {"section": "vesti"}
        assert match("preskoči na hakatone").args == {"section": "hakatoni"}
        assert match("pređi na Todoist").args == {"section": "todoist"}
        assert match("preskoči").args == {"section": ""}
        assert match("ponovi pitanje o vremenu") is None or match("ponovi pitanje o vremenu").name != "report_repeat"
    finally:
        rr.install(None)


def test_dry_mode_never_reads(env):
    fake, reader, *_ = env
    reader.offer(*meta_body())
    rr.install(reader)
    dryrun.start()
    try:
        said = rr.command("read", {"part": "jutro"})
        seen = dryrun.take()
    finally:
        dryrun.stop()
        rr.install(None)
    assert "Probno" in said and not fake.said
    assert seen and seen[0]["name"] == "report_reader" and seen[0]["args"]["cmd"] == "read"


def test_tool_block_flag(env):
    fake, reader, *_ = env
    rr.install(reader)
    try:
        assert not rr.blocking()
        reader.reading = True
        assert rr.blocking()
    finally:
        rr.install(None)


def test_morning_routine_uses_pregled_type_and_script(tmp_path):
    from core import duet_results

    (tmp_path / "duet-output").mkdir()
    (tmp_path / "duet-output" / "20261217-0650_pregled.md").write_text(DOC, encoding="utf-8")
    src = duet_results.Sources(duet_dir=tmp_path, local_dirs=[], agenda_path=tmp_path / "none.json", timeout=5)
    answer = duet_results.morning(duet_results.load(src), NOW)
    assert "sedamnaestog decembra" in answer.text and "Prva vest" in answer.text


def test_answers_count_only_while_the_question_is_open(env, monkeypatch):
    fake, reader, clock, wall, store = env
    monkeypatch.setattr(rr, "READER", reader)
    assert rr.match(["da"]) is None
    ident = reader.offer(*meta_body())
    reader.tick(force=True)
    for said, name in (("da", "report_yes"), ("može pročitaj ga", "report_yes"), ("ne hvala", "report_later"),
                       ("ne sada", "report_later"), ("kasnije", "report_later"), ("nema potrebe", "report_later")):
        assert rr.match(rr.words(said)) == (name, {"report": ident}), said
    assert rr.match(rr.words("da li je napolju hladno")) is None
    clock[0] += rr.ANSWER_S + 1
    assert rr.match(["da"]) is None


def test_no_keeps_the_report_for_later(env):
    fake, reader, clock, wall, store = env
    reader.offer(*meta_body())
    reader.tick(force=True)
    assert "pročitaj izveštaj" in reader.run_command("later", {})
    clock[0] += 100
    assert not reader.tick(force=True) and len(fake.said) == 1
    assert reader.run_command("read", {"part": ""}).startswith("Čitam")


def test_another_question_closes_the_offer(env, monkeypatch):
    fake, reader, *_ = env
    monkeypatch.setattr(rr, "READER", reader)
    reader.offer(*meta_body())
    reader.tick(force=True)
    assert reader.busy()
    reader.heard("Koliko je sati?")
    assert not reader.busy() and rr.match(["da"]) is None


def test_a_cut_question_is_asked_again_but_not_forever(env):
    fake, reader, clock, wall, store = env
    reader.say = lambda text, prompt: fake.said.append((text, prompt)) or False
    reader.offer(*meta_body())
    for _ in range(6):
        reader.tick(force=True)
        clock[0] += rr.ANSWER_S + 1
    assert len(fake.said) == rr.ASK_TRIES


def test_asking_for_the_report_after_no_reads_it(env, monkeypatch):
    fake, reader, *_ = env
    monkeypatch.setattr(rr, "READER", reader)
    reader.offer(*meta_body())
    reader.tick(force=True)
    reader.run_command("later", {})
    assert rr.match(rr.words("pročitaj izveštaj")) == ("report_read", {"part": ""})


def test_a_question_nobody_heard_stays_pending(env, monkeypatch):
    fake, reader, clock, wall, store = env
    monkeypatch.setattr(rr, "READER", reader)
    reader.say = lambda text, prompt: fake.said.append((text, prompt))
    ident = reader.offer(*meta_body())
    reader.tick(force=True)
    assert rr.match(["da"]) is None and store.load()["reports"][ident]["state"] == rr.PENDING
    assert not reader.tick(force=True) and len(fake.said) == 1
    clock[0] += rr.RETRY_S + 1
    assert reader.tick(force=True) and len(fake.said) == 2


def test_half_a_sentence_does_not_answer_the_question(monkeypatch):
    from concurrent.futures import Future

    from core.basics import service

    ran = []

    def compute(hit):
        ran.append(hit.name)
        done = Future()
        done.set_result("Čitam, ser.")
        return done

    basics = type("B", (), {"stale": False, "_clock": staticmethod(lambda: 0.0), "compute": staticmethod(compute),
                            "expect": lambda *a: None, "clear": lambda *a: None, "hearing": lambda *a: None,
                            "_show": lambda *a: None})()
    monkeypatch.setattr(service, "match", lambda text: service.Hit("report_yes", service.READ, {}) if text == "Da" else None)
    turn = service.VoiceTurn(basics)
    turn.heard("Da")
    assert not turn.sound(b"x") and not ran
    turn.heard(" li imam nešto danas")
    assert turn.complete()[0] == "" and not ran
    turn = service.VoiceTurn(basics)
    turn.heard("Da")
    turn.sound(b"x")
    assert turn.complete()[0] == "Čitam, ser." and ran == ["report_yes"]
