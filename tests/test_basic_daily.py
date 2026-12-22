import json

from core import dryrun, selftests
from core.basictest import daily, offline, runner
from plugins import self_test


def fake_report(bad=()):
    rows = [{"key": "vreme-01", "ok": "vreme-01" not in bad, "verdict": "pogrešno", "why": "privatno", "excerpt": "privatno"}]
    return {"rows": rows, "sentence": "Osnovni test: gotovo."}


def test_a_running_copy_answers_the_questions_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPORTS", tmp_path)
    (tmp_path / "osnovno-20261214-100000.json").write_text("{}", encoding="utf-8")
    (tmp_path / "osnovno-pre.json").write_text("{}", encoding="utf-8")

    def signal(command):
        assert command == "testiraj-osnovno"
        (tmp_path / "osnovno-20261215-100000.json").write_text(json.dumps(fake_report()), encoding="utf-8")
        return True

    ok, text = daily.run(report=None, signal=signal, wait=1, local=lambda: 1 / 0)
    assert ok and "kroz njega" in text


def test_without_a_running_copy_only_the_local_part_runs_and_it_says_so():
    ok, text = daily.run(report=None, signal=lambda c: False, local=fake_report)
    assert ok and "nije bio pokrenut" in text


def test_a_copy_that_does_not_finish_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPORTS", tmp_path)
    ok, text = daily.run(report=None, signal=lambda c: True, wait=0, local=fake_report)
    assert ok and "nije završio" in text


def test_a_failure_is_reported_without_private_text():
    sent = []
    ok, _ = daily.run(report=lambda *a: sent.append(a), signal=lambda c: False, local=lambda: fake_report(("vreme-01",)))
    assert not ok and sent[0][0] == "bug_report" and "vreme-01" in sent[0][2] and "privatno" not in sent[0][2]


def test_the_local_part_checks_itself_against_the_machine(tmp_path, monkeypatch):
    from core.basictest.questions import QUESTIONS

    monkeypatch.setattr(runner, "REPORTS", tmp_path)
    some = [q for q in QUESTIONS if q.key in ("vreme-01", "vreme-05", "otvori-01", "opšte-02")]
    report = offline.run(some)
    assert [r["ok"] for r in report["rows"]] == [True] * 3 and "opšte-02" in report["note"]
    assert report["mode"] == offline.MODE and not dryrun.active()
    assert "bez pokrenutog Vortisa" in report["sentence"]


def test_the_words_testiraj_osnovno_start_the_set():
    class Presence:
        on_basic_test = staticmethod(lambda: "Pokrećem osnovni test")

    class Player:
        presence = Presence()

    assert selftests.wants_basic("testiraj osnovno") and not selftests.wants_basic("testiraj sve")
    assert self_test.run({"text": "testiraj osnovno"}, player=Player()) == "Pokrećem osnovni test"
    assert "dok je Vortis pokrenut" in self_test.run({"text": "testiraj osnovno"})


def test_a_right_answer_with_a_picture_is_counted_but_not_reported_as_a_bug():
    row = {"key": "opšte-02", "ok": False, "answer_right": True, "heavy": [], "verdict": "nepotrebna radnja"}
    sent = []
    result = {"rows": [row], "sentence": "tačno 0 od 1"}
    ok, text = daily.run(report=lambda *a: sent.append(a), signal=lambda c: False, local=lambda: result)
    assert ok and sent == [] and "tačno 0 od 1" in text
    row["heavy"] = ["operate"]
    ok, _ = daily.run(report=lambda *a: sent.append(a), signal=lambda c: False, local=lambda: result)
    assert not ok and len(sent) == 1


def test_the_report_names_the_outage_and_who_answered():
    base = {"ok": False, "answer_right": False, "why": "privatno", "excerpt": "privatno"}
    rows = [{**base, "key": "opšte-06", "verdict": "greška modela", "down": "model nije odgovorio na vreme", "source": "objašnjenje"},
            {**base, "key": "opšte-02", "verdict": "pogrešno", "down": "", "source": "lokalni model"}]
    sent = []
    daily.run(report=lambda *a: sent.append(a), signal=lambda c: False, local=lambda: {"rows": rows, "sentence": "x"})
    body = sent[0][2]
    assert "- opšte-06: greška modela (model nije odgovorio na vreme; izvor: objašnjenje)" in body
    assert "- opšte-02: pogrešno (izvor: lokalni model)" in body and "privatno" not in body
