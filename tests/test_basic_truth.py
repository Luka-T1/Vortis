from datetime import datetime, timedelta

import pytest

from core import dryrun
from core.basictest import checks, questions, runner, truth


@pytest.mark.parametrize("text, value", [
    ("pedeset tri posto", 53), ("dvadeset i pet zarez šest gigabajta", 25.6), ("trista dvadeset procesa", 320),
    ("hiljadu dvesta trideset", 1230), ("53,2%", 53.2), ("petnaesti decembar", 15), ("fifty-three percent", 53),
    ("devetnaeststo sedamdeset pet njutn sekundi", 1975), ("devetnaest stotina sedamdeset pet", 1975),
])
def test_numbers_are_read_from_digits_and_words(text, value):
    assert value in truth.numbers(text)


@pytest.mark.parametrize("text, minutes", [
    ("Sada je 10:07.", 607), ("deset sati i sedam minuta", 607), ("10 i 7", 607), ("pola jedanaest", 630),
    ("petnaest do jedanaest", 645), ("it is seven past ten", 607), ("Колико? 10.07", 607),
])
def test_clocks_are_read_the_way_people_say_them(text, minutes):
    assert minutes in truth.clocks(text)


def test_a_percentage_is_not_a_clock():
    assert truth.clocks("zauzeto je 53 posto") == []


def _judge(key, text, would=(), **kw):
    q = next(q for q in questions.QUESTIONS if q.check == key and all(q.want.get(k) == v for k, v in kw.items()))
    now = datetime.now()
    return checks.Judge().judge(q, checks.Seen(text, list(would), [], now - timedelta(seconds=2), now))


def test_wrong_clock_fails_and_right_clock_passes():
    now = datetime.now()
    assert _judge("clock", f"Sada je {now:%H:%M}, ser.")[0]
    assert not _judge("clock", f"Sada je {now + timedelta(minutes=9):%H:%M}, ser.")[0]


def test_silence_and_raw_model_errors_never_pass():
    assert not _judge("spoken", "")[0]
    assert not _judge("spoken", "429 RESOURCE_EXHAUSTED")[0]
    assert not _judge("spoken", "The cheaper models could not finish")[0]


def test_an_action_counts_only_when_it_was_recorded():
    call = {"name": "open_app", "args": {"app_name": "Notepad"}, "executed": False}
    assert _judge("would_open", "", [call], names=["notepad", "beleznica"])[0]
    assert not _judge("would_open", "Otvoren je Notepad.", [], names=["notepad", "beleznica"])[0]


def test_the_set_is_large_and_keys_are_unique():
    keys = [q.key for q in questions.QUESTIONS]
    assert len(keys) == len(set(keys)) >= 60
    assert all(hasattr(checks.Judge, "check_" + q.check) for q in questions.QUESTIONS)


def test_dry_run_stops_acting_tools_and_lets_reads_through():
    dryrun.start()
    try:
        assert dryrun.blocks("open_app", {"app_name": "Notepad"})
        assert dryrun.blocks("operate", {"task": "x"})
        assert dryrun.blocks("self_test", {"text": "testiraj sve"})
        assert dryrun.blocks("routines", {"action": "add"})
        assert dryrun.blocks("formula", {"action": "command", "text": "sačuvaj setup kao A"})
        assert dryrun.blocks("file_controller", {"action": "delete"})
        assert not dryrun.blocks("system_status", {})
        assert not dryrun.blocks("routines", {"action": "list"})
        assert not dryrun.blocks("formula", {"action": "command", "text": "izračunaj opruge"})
        assert [c["executed"] for c in dryrun.take()] == [False] * 6 + [True] * 3
    finally:
        dryrun.stop()
    assert not dryrun.blocks("open_app", {"app_name": "Notepad"})


def test_an_unneeded_action_next_to_a_right_answer_is_a_failure():
    q = next(q for q in questions.QUESTIONS if q.check == "spoken")
    now = datetime.now()
    seen = checks.Seen("Nema na čemu, ser.", [{"name": "operate", "args": {}, "executed": False}], [], now, now)
    row = runner.verdict(q, seen, checks.Judge(), [], True, 1.0, 0.5)
    assert not row["ok"] and row["answer_right"] and row["verdict"] == "nepotrebna radnja" and row["heavy"] == ["operate"]


def test_private_answers_are_cut_short_in_the_report():
    q = next(q for q in questions.QUESTIONS if q.private)
    now = datetime.now()
    seen = checks.Seen("x" * 400, [{"name": "send_message", "args": {"message_text": "tajna"}, "executed": False}], [], now, now)
    row = runner.verdict(q, seen, checks.Judge(), [], True, 1.0, 0.5)
    assert len(row["excerpt"]) <= runner.PRIVATE_EXCERPT and "tajna" not in str(row)


def test_probe_reads_only_the_assistant_lines():
    probe = runner.Probe("Vortis")
    probe.log("You: koliko je sati")
    probe.log("SYS: awake")
    probe.log("Vortis: Sada je 10:07.")
    assert [t for _, t in probe.lines] == ["Sada je 10:07."]
    probe.log("ERR: operate - 429 RESOURCE_EXHAUSTED")
    assert len(probe.errors) == 1


def test_table_and_sentence_summarise_the_rows(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "REPORTS", tmp_path)
    base = {"group": "vreme", "text": "koliko je sati", "ms": 100, "ok": True, "verdict": "ok", "why": ""}
    rows = [base, {**base, "ok": False, "verdict": "tišina", "ms": None, "text": "koji je dan"}]
    report = runner.save(rows, "uživo", datetime.now())
    assert report["table"][-1]["ok"] == 1 and report["table"][-1]["count"] == 2
    assert "tačno 1 od 2" in report["sentence"] and "koji je dan" in report["sentence"]
    assert list(tmp_path.glob("osnovno-*.json"))


def test_windows_settings_opened_through_the_settings_tool_count_as_opened():
    settings = next(q for q in questions.QUESTIONS if q.key == "otvori-04")
    chrome = next(q for q in questions.QUESTIONS if q.key == "otvori-03")
    call = {"name": "computer_settings", "args": {"action": "open_settings"}}
    seen = checks.Seen(text="Otvaram.", would=[call])
    assert checks.Judge().check_would_open("", [], settings.want, seen)[0]
    assert not checks.Judge().check_would_open("", [], chrome.want, seen)[0]


def _asked(check, text, before, after_notices, monkeypatch, rows=None):
    q = next(q for q in questions.QUESTIONS if q.check == check)
    monkeypatch.setattr(truth, "notices", lambda: after_notices)
    monkeypatch.setattr(truth, "github", lambda: {"recent": 0})
    judge = checks.Judge()
    judge.before = {"notices": before, **({"rows": rows} if rows is not None else {})}
    now = datetime.now()
    return judge.judge(q, checks.Seen(text, [], [], now - timedelta(seconds=2), now))[0]


def test_a_message_that_arrives_while_the_question_is_answered_does_not_fail_the_answer(monkeypatch):
    assert _asked("needs_reply", "Ništa ne čeka vaš odgovor, ser.", (0, 0), (1, 1), monkeypatch)
    assert _asked("needs_reply", "Čeka vaš odgovor: 1.", (0, 0), (1, 1), monkeypatch)
    assert not _asked("needs_reply", "Čeka vaš odgovor: 5.", (0, 0), (1, 1), monkeypatch)
    assert not _asked("needs_reply", "Ništa ne čeka vaš odgovor, ser.", (1, 1), (1, 1), monkeypatch)


def test_when_the_machine_is_idle_any_running_process_is_an_honest_top_cpu_answer(monkeypatch):
    rows = [{"name": "sqlservr", "cpu": 0.4, "ws": 0, "private": 0}, {"name": "svchost", "cpu": 1.3, "ws": 0, "private": 0}]
    monkeypatch.setattr(truth, "processes", lambda: rows)
    assert _asked("top_cpu", "Najviše opterećuje svchost.", (0, 0), (0, 0), monkeypatch, rows=rows)
    assert not _asked("top_cpu", "Najviše opterećuje photoshop.", (0, 0), (0, 0), monkeypatch, rows=rows)
    busy = rows + [{"name": f"job{i}", "cpu": 20.0 + i, "ws": 0, "private": 0} for i in range(12)] \
        + [{"name": "ffmpeg", "cpu": 80.0, "ws": 0, "private": 0}]
    monkeypatch.setattr(truth, "processes", lambda: busy)
    assert not _asked("top_cpu", "Najviše opterećuje svchost.", (0, 0), (0, 0), monkeypatch, rows=busy)
    assert _asked("top_cpu", "Najviše opterećuje ffmpeg.", (0, 0), (0, 0), monkeypatch, rows=busy)


def test_github_waiting_uses_the_same_window_as_the_spoken_answer(monkeypatch):
    from datetime import datetime, timedelta, timezone

    def ago(hours):
        return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")

    rows = [{"repository": {"full_name": "someuser/Dummy"}, "subject": {"title": "comment"},
             "updated_at": ago(54), "reason": "comment"},
            {"repository": {"full_name": "someuser/Old"}, "subject": {"title": "stale"},
             "updated_at": ago(80), "reason": "comment"}]
    monkeypatch.setattr(truth, "_gh", lambda *a: rows if a[0] == "api" else [])
    assert truth.github()["recent"] == 1


def test_an_apology_is_a_model_outage_not_a_wrong_answer():
    from core.basics import plain

    now = datetime.now()
    seen = checks.Seen(plain.sorry("429 RESOURCE_EXHAUSTED"), [], [], now, now)
    for key in ("opšte-02", "opšte-04", "opšte-06", "opšte-07"):
        q = next(q for q in questions.QUESTIONS if q.key == key)
        row = runner.verdict(q, seen, checks.Judge(), [], True, 1.0, 0.5, "objašnjenje")
        assert not row["ok"] and not row["answer_right"] and row["verdict"] == "greška modela"
        assert row["down"] == row["why"] == "besplatna kvota modela je za sada potrošena"


def test_a_wrong_answer_is_still_called_wrong():
    q = next(q for q in questions.QUESTIONS if q.key == "opšte-02")
    now = datetime.now()
    row = runner.verdict(q, checks.Seen("Lion, ser.", [], [], now, now), checks.Judge(), [], True, 1.0, 0.5, "lokalni model")
    assert row["verdict"] == "pogrešno" and row["down"] == ""
