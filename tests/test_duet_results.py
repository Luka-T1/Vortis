import time
from datetime import date, datetime, timedelta, timezone

import pytest

from core import agenda, duet_bridge, duet_results as dr
from core.routines import ownership
from plugins import routine_answers

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=timezone(timedelta(hours=1)))


@pytest.fixture
def box(tmp_path, monkeypatch):
    drive = tmp_path / "drive"
    (drive / "duet-output").mkdir(parents=True)
    (drive / "done").mkdir()
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    monkeypatch.setattr(ownership, "OWNERS_PATH", tmp_path / "owners.json")

    class Box:
        pass

    b = Box()
    b.drive, b.local, b.tmp = drive, local, tmp_path
    b.sources = dr.Sources(duet_dir=drive, local_dirs=(local,), agenda_path=agenda.PATH, timeout=3.0)
    monkeypatch.setattr(dr, "default_sources", lambda: b.sources)
    return b


def put(box, name, meta, body="", folder="done"):
    base = {"from": "duet", "type": "result", "priority": "low"}
    base.update(meta)
    path = box.drive / folder / name
    path.write_text(duet_bridge.build_document(base, body), encoding="utf-8")
    return path


def put_items(box, name, routine, hour, items, minute=0):
    rows = "".join(f"  - {{{', '.join(f'{k}: {v!r}' for k, v in row.items())}}}\n" for row in items)
    (box.drive / "done" / name).write_text(
        f"---\nfrom: duet\ntype: result\nroutine: {routine}\ncreated: {stamp(hour, minute)}\nitems:\n{rows}---\n\nTekst\n",
        encoding="utf-8")


def stamp(hour, minute=0, day=15):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone(timedelta(hours=1))).isoformat()


def ask(text):
    return dr.respond(text, now=NOW)


def test_fold_removes_diacritics_and_reads_cyrillic():
    assert dr.fold("Šta je bilo u jutarnjem pregledu?") == "sta je bilo u jutarnjem pregledu?"
    assert dr.fold("Колоквијум Ђорђе") == "kolokvijum djordje"
    assert dr.fold("ČEKAJ ćaća žaba") == "cekaj caca zaba"


@pytest.mark.parametrize("text,expected", [
    ("šta je bilo u jutarnjem pregledu", "morning"),
    ("sta je bilo u jutarnjem pregledu", "morning"),
    ("ШТА ЈЕ БИЛО У ЈУТАРЊЕМ ПРЕГЛЕДУ", "morning"),
    ("koji hakatoni su aktuelni", "hackathons"),
    ("ima li novih hakatona", "hackathons"),
    ("kad mi je sledeći kolokvijum", "exam"),
    ("kad je sledeci kolokvijuma", "exam"),
    ("koliko kolokvijumi ostalo", "exam"),
    ("када ми је колоквијум", "exam"),
    ("kad mi je ispit", "exam"),
    ("ima li novih konkursa", "contests"),
    ("na koji konkurs da se prijavim", "contests"),
    ("šta ima u vestima", "news"),
    ("ima li vesti", "news"),
    ("šta je na agendi", "agenda"),
    ("sta je na agendi danas", "agenda"),
    ("koje rutine imam", "routines"),
    ("ko ih radi", "routines"),
    ("koje rutine radi Duet", "routines"),
])
def test_intents_survive_inflection_missing_diacritics_and_cyrillic(text, expected):
    assert dr.intent(text) == expected


@pytest.mark.parametrize("text", ["kakvo je vreme", "otvori kalkulator", "", None, "pošalji poruku"])
def test_other_questions_are_not_ours(text):
    assert dr.intent(text) is None
    assert dr.answer(text, now=NOW) is None


def test_morning_overview_names_file_time_and_age(box):
    put(box, "20261215-0700_pregled.md",
        {"id": "20261215-0700_pregled", "routine": "pregled", "created": stamp(7)},
        "# Jutarnji pregled\n\n- Trening u 11:00\n- Kolokvijum u sredu\n")
    result = ask("šta je bilo u jutarnjem pregledu")
    assert result.found and result.intent == "morning"
    assert "20261215-0700_pregled.md" in result.text
    assert "15.12.2026. u 07:00" in result.text
    assert "pre 3 h" in result.text
    assert "Trening u 11:00" in result.text
    assert result.source == "20261215-0700_pregled.md"
    assert result.age_seconds == 3 * 3600


def test_morning_overview_without_routine_field_is_found_by_name(box):
    put(box, "20261215-0700_jutarnji-pregled.md", {"created": stamp(7)}, "Danas je sve mirno.")
    assert ask("jutarnji pregled").found


def test_speak_field_wins_for_the_spoken_summary(box):
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7),
                                          "speak": "Danas je mirno, trening u 11."}, "Dugačak tekst")
    assert "Danas je mirno, trening u 11." in ask("pregled").text


def test_newest_file_wins_across_inbox_and_done(box):
    put(box, "20261214-0700_pregled.md", {"routine": "pregled", "created": stamp(7, day=14)}, "Stari pregled")
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)}, "Novi pregled",
        folder="duet-output")
    text = ask("jutarnji pregled").text
    assert "Novi pregled" in text and "Stari pregled" not in text
    assert "20261215-0700_pregled.md" in text


def test_no_data_says_so_and_who_supplies_it(box):
    for question in ("jutarnji pregled", "koji hakatoni su aktuelni", "ima li novih konkursa",
                     "šta ima u vestima"):
        result = ask(question)
        assert not result.found
        assert result.text.startswith("Nemam podatke")
        assert "Duet" in result.text
        assert "Traceback" not in result.text and "Error" not in result.text


def test_old_data_is_marked_as_old(box):
    put(box, "20261210-0700_pregled.md", {"routine": "pregled", "created": stamp(7, day=10)}, "Stari sadržaj")
    text = ask("pregled").text
    assert "pre 5 dana" in text and "star" in text


def test_hackathons_skip_past_deadlines_and_sort(box):
    put(box, "20261215-0700_hakatoni.md", {"routine": "hakatoni", "created": stamp(7)}, """TL;DR: tri aktuelna.

```yaml
items:
  - {name: Stari hak, deadline: 2026-12-01}
  - {name: Kasni hak, deadline: 2026-12-28, url: "https://example.org/k"}
  - {name: Bliski hak, deadline: 2026-12-18}
  - {name: Bez roka}
```
""")
    result = ask("koji hakatoni su aktuelni")
    names = [i["name"] for i in result.data["items"]]
    assert names == ["Bliski hak", "Kasni hak", "Bez roka"]
    assert result.data["skipped_past"] == 1
    assert "Stari hak" not in result.text
    assert "18.12.2026." in result.text and "20261215-0700_hakatoni.md" in result.text


def test_hackathons_from_front_matter_list_and_dotted_dates(box):
    (box.drive / "done" / "20261215-0700_hakatoni.md").write_text(
        "---\nfrom: duet\ntype: result\nroutine: hakatoni\ncreated: 2026-12-15T07:00:00+01:00\n"
        "items:\n  - {naziv: AID hack, rok: '20.12.2026'}\n  - {naziv: Prosli, rok: '1.12.2026.'}\n---\n\nTekst\n",
        encoding="utf-8")
    result = ask("hakatoni")
    assert [i["name"] for i in result.data["items"]] == ["AID hack"]


def test_hackathons_from_plain_markdown_bullets(box):
    put(box, "20261215-0700_hakatoni.md", {"routine": "hakatoni", "created": stamp(7)},
        "- Devpost Alpha, rok 14. decembar 2026\n- Devfolio Beta, rok 22. decembra 2026\n- Gamma bez datuma\n")
    names = [i["name"] for i in ask("hakatoni").data["items"]]
    assert names[0].startswith("Devfolio Beta") and any(n.startswith("Gamma") for n in names)
    assert not any(n.startswith("Devpost Alpha") for n in names)


def test_hackathons_all_expired_is_a_clear_answer(box):
    put(box, "20261215-0700_hakatoni.md", {"routine": "hakatoni", "created": stamp(7)},
        "```yaml\nitems:\n  - {name: A, deadline: 2026-11-01}\n```")
    result = ask("hakatoni")
    assert result.found and "Nema aktuelnih" in result.text and result.data["items"] == []


def test_contests_use_the_same_format(box):
    put_items(box, "20261215-0705_konkursi.md", "konkursi", 7,
              [{"name": "Stipendija TU Graz", "deadline": "2027-01-15"}], 5)
    result = ask("ima li novih konkursa")
    assert result.found and "Stipendija TU Graz" in result.text and "15.01.2027." in result.text


def test_news_lists_titles(box):
    put_items(box, "20261215-0710_vesti.md", "vesti", 7,
              [{"title": "Nova verzija modela"}, {"title": "Fizika: rezultat"}], 10)
    text = ask("šta ima u vestima").text
    assert "1) Nova verzija modela" in text and "2) Fizika: rezultat" in text


def test_news_without_items_uses_a_summary(box):
    put(box, "20261215-0710_vesti.md", {"routine": "vesti", "created": stamp(7, 10)},
        "Danas je malo vesti.\n\nNe mnogo toga.")
    assert "Danas je malo vesti" in ask("vesti").text


def exam_agenda(box, rows, name="20261215-0700_agenda.md"):
    body = "```yaml\ndays:\n" + "".join(
        f"  - date: {d}\n    events:\n" + "".join(
            f"      - {{title: \"{t}\", start: \"{s}\"}}\n" for t, s in evs) + "    todoist_due: []\n"
        for d, evs in rows) + "```\n"
    put(box, name, {"type": "agenda", "date": "2026-12-15", "created": stamp(7)}, body)


def test_next_exam_comes_from_the_days_ahead(box):
    exam_agenda(box, [("2026-12-16", [("Predavanje", "2026-12-16T09:00:00+01:00")]),
                      ("2026-12-19", [("Kolokvijum: Mehanika", "2026-12-19T09:00:00+01:00")]),
                      ("2026-12-22", [("Kolokvijum: Prevodioci", "2026-12-22T19:15:00+01:00")])])
    result = ask("kad mi je sledeći kolokvijum")
    assert result.found and "Kolokvijum: Mehanika" in result.text
    assert "subota 19.12.2026. u 09:00" in result.text and "za 4 dana" in result.text
    assert "20261215-0700_agenda.md" in result.text and "pre 3 h" in result.text
    assert result.data["others"][0]["title"] == "Kolokvijum: Prevodioci"


def test_exam_in_the_past_is_ignored(box):
    exam_agenda(box, [("2026-12-10", [("Kolokvijum: Stari", "2026-12-10T09:00:00+01:00")])])
    result = ask("kad mi je kolokvijum")
    assert not result.found and "Duet" in result.text and "Stari" not in result.text


def test_exam_inflected_question_and_ispit(box):
    exam_agenda(box, [("2026-12-17", [("Ispit iz fizike", "2026-12-17T12:00:00+01:00")])])
    assert ask("koliko je do ispita").found
    assert not ask("kad su kolokvijumi").found


def test_exam_without_any_agenda_names_the_supplier(box):
    result = ask("kad mi je sledeći kolokvijum")
    assert not result.found
    assert result.text.startswith("Nemam podatke") and "Duet" in result.text


def test_exam_found_only_in_the_morning_overview_text(box):
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)},
        "- Trening u 11:00\n- Kolokvijum iz mehanike 18.12.2026.\n")
    result = ask("kad mi je kolokvijum")
    assert result.found and "18.12.2026." in result.text and "20261215-0700_pregled.md" in result.text


def test_agenda_json_is_read_when_no_files_arrived(box):
    agenda.store({"date": "2026-12-15", "events": [{"title": "Sastanak", "start": "2026-12-15T13:00:00+01:00"}],
                  "todoist_due": [{"title": "A", "due": "2026-12-15", "overdue": True},
                                  {"title": "B", "due": "2026-12-15", "overdue": False}]}, date(2026, 12, 15))
    result = ask("šta je na agendi")
    assert result.found
    assert "agenda.json" in result.text and "danas 15.12." in result.text
    assert "13:00 Sastanak" in result.text and "Todoist 2, kasni 1" in result.text


def test_agenda_with_nothing_says_so(box):
    result = ask("šta je na agendi")
    assert not result.found and "Nemam podatke" in result.text


def test_agenda_file_newer_than_json_wins(box):
    agenda.store({"date": "2026-12-15", "events": [{"title": "Stari", "start": "2026-12-15T09:00:00+01:00"}],
                  "todoist_due": []}, date(2026, 12, 15))
    stamp_old = NOW.timestamp() - 6 * 3600
    import os

    os.utime(agenda.PATH, (stamp_old, stamp_old))
    exam_agenda(box, [("2026-12-15", [("Novi", "2026-12-15T15:00:00+01:00")])])
    text = ask("agenda").text
    assert "Novi" in text and "Stari" not in text and "20261215-0700_agenda.md" in text


def test_routines_list_says_who_runs_what(box):
    text = ask("koje rutine imam").text
    assert text.startswith("Duet vodi:") and "Jutarnji pregled" in text
    assert "Vortis vodi:" in text and "Podsetnici za događaje" in text and "Dnevni testovi" in text
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)}, "x")
    assert "jutarnji pregled pre 3 h" in ask("koje rutine imam").text


def test_routine_moved_back_to_vortis_is_listed_under_vortis(box):
    ownership.set_owner("news_watch", ownership.VORTIS)
    text = ask("ko radi rutine").text
    assert "Vraćene su Vortisu: Praćenje vesti" in text


def test_local_copy_of_a_card_is_found(box):
    (box.local / "2026-12-15-0715-duet-hakatoni.md").write_text(
        "# Duet hakatoni\n\n- Lokalni hak, rok 30. decembar 2026\n", encoding="utf-8")
    result = ask("hakatoni")
    assert result.found and "Lokalni hak" in result.text and "2026-12-15-0715-duet-hakatoni.md" in result.text


def test_results_folder_files_without_duet_in_the_name_are_ignored(box):
    (box.local / "2026-12-15-0715-hakatoni.md").write_text("# hakatoni\n- X\n", encoding="utf-8")
    results = box.tmp / "results"
    results.mkdir()
    (results / "2026-12-15-0715-hakatoni.md").write_text("# hakatoni\n- X\n", encoding="utf-8")
    box.sources.local_dirs = (results,)
    assert not ask("hakatoni").found


def test_missing_drive_is_not_an_error(box):
    box.sources.duet_dir = box.tmp / "G-missing"
    result = ask("jutarnji pregled")
    assert not result.found
    assert "nije dostupan" in result.text and "Duet" in result.text


def test_unset_drive_is_not_an_error(box):
    box.sources.duet_dir = None
    result = ask("hakatoni")
    assert not result.found and result.problems


def test_slow_drive_is_given_up_on(box, monkeypatch):
    def slow(*args, **kwargs):
        time.sleep(5)
        return []

    monkeypatch.setattr(dr, "_scan_folder", slow)
    box.sources.timeout = 0.3
    started = time.monotonic()
    result = ask("jutarnji pregled")
    assert time.monotonic() - started < 2.5
    assert not result.found and "nije dostupan" in result.text


def test_broken_and_oversized_files_are_skipped(box):
    (box.drive / "done" / "20261215-0600_pregled.md").write_bytes(b"\xff\xfe\x00broken")
    (box.drive / "done" / "20261215-0601_pregled.md").write_text("---\n: : nope\n---\nx", encoding="utf-8")
    big = box.drive / "done" / "20261215-0602_pregled.md"
    big.write_text("x" * (dr.MAX_BYTES + 10), encoding="utf-8")
    put(box, "20261215-0500_pregled.md", {"routine": "pregled", "created": stamp(5)}, "Dobar sadržaj")
    assert "Dobar sadržaj" in ask("pregled").text


def test_plain_function_returns_a_string_or_none(box):
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)}, "Sve ok")
    assert isinstance(dr.answer("jutarnji pregled", now=NOW), str)
    assert dr.answer("koliko je sati", now=NOW) is None


def test_plugin_answers_and_never_raises(box, monkeypatch):
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)}, "Sve ok")
    assert "Sve ok" in routine_answers.run({"question": "šta je bilo u jutarnjem pregledu"})
    assert "not a question" in routine_answers.run({"question": "kakvo je vreme"})
    assert "which routine" in routine_answers.run({})
    monkeypatch.setattr(dr, "answer", lambda text: (_ for _ in ()).throw(RuntimeError("boom")))
    assert "could not be read" in routine_answers.run({"question": "šta ima u vestima"})


def test_overview_request_is_shown_and_not_read(box, monkeypatch):
    from core.basics import answers, match
    from gui import web_hud

    shown = []
    monkeypatch.setattr(web_hud, "show_doc", lambda title, **k: shown.append(k["text"]))
    assert "Sve ok" not in str(dr.on_screen("pokaži jutarnji pregled"))
    put(box, "20261215-0700_pregled.md", {"routine": "pregled", "created": stamp(7)}, "Sve ok")
    shown.clear()
    for ask_for in ("pokaži jutarnji pregled", "daj mi jutarnji pregled"):
        hit = match.match(ask_for)
        assert hit.name == "morning"
        said = answers.morning(hit.args)
        assert "na ekranu" in said and "Sve ok" not in said
    assert shown == ["Sve ok", "Sve ok"]
    assert dr.on_screen("šta je bilo u jutarnjem pregledu") is None
    for ask_for in ("pročitaj jutarnji pregled", "možeš li da mi pročitaš jutarnji pregled",
                    "hoću da pročitaš jutarnji pregled"):
        assert dr.on_screen(ask_for) is None
        assert match.match(ask_for).name == "report_read"


def test_routine_result_is_shown_but_not_spoken(box):
    main = pytest.importorskip("main")
    app = main.JarvisLive.__new__(main.JarvisLive)
    cards, said = [], []
    app.ui = type("UI", (), {"write_log": lambda self, t: None})()
    app._duet_card = lambda title, body: cards.append(title)
    app.deliver_say = said.append
    info = {"type": "result", "title": "Pregled", "body": "x", "speak": "Rec", "routine": "pregled"}
    app._on_duet("high", "Pregled", info)
    assert cards == ["Pregled"] and said == []
    app._on_duet("high", "Drugo", {**info, "routine": ""})
    assert said


def test_bridge_keeps_the_routine_name_of_a_result():
    info = duet_bridge.result_info({"type": "result", "routine": "hakatoni"}, "# H", "low")
    assert info["routine"] == "hakatoni"
    assert duet_bridge.result_info({"type": "result"}, "# H", "low")["routine"] == ""
