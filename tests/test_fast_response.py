import json
import threading
import time

import pytest

from core import gemini, installed_apps as I, model_health
from core.tasks import brain

APPS = [I.App(name="Calculator", launch="calc!App", kind="appid", ids=["calculator"])]
NEW = APPS + [I.App(name="Blender", launch="blender!App", kind="appid", ids=["blender"])]


@pytest.fixture
def reader(monkeypatch):
    calls = []
    box = {"apps": NEW, "wait": 0.0}

    def read():
        calls.append(time.monotonic())
        time.sleep(box["wait"])
        return list(box["apps"])

    monkeypatch.setattr(I, "_OS", "Windows")
    monkeypatch.setattr(I, "_read_windows", read)
    monkeypatch.setattr(I, "_cache", (0.0, []))
    monkeypatch.setattr(I, "_refreshing", threading.Event())
    box["calls"] = calls
    return box


def settle():
    end = time.monotonic() + 5
    while I._refreshing.is_set() and time.monotonic() < end:
        time.sleep(0.01)


def test_an_expired_list_answers_at_once_and_is_renewed_behind(reader, monkeypatch):
    reader["wait"] = 0.4
    monkeypatch.setattr(I, "_cache", (time.monotonic() - I.CACHE_S - 1, list(APPS)))
    began = time.monotonic()
    assert I.catalog() == APPS
    assert time.monotonic() - began < 0.3
    settle()
    assert I.catalog() == NEW and len(reader["calls"]) == 1


def test_the_list_survives_a_restart(reader, monkeypatch):
    assert I.catalog() == NEW
    monkeypatch.setattr(I, "_cache", (0.0, []))
    reader["wait"] = 0.4
    began = time.monotonic()
    assert I.catalog() == NEW
    assert time.monotonic() - began < 0.3
    settle()


def test_a_failed_read_keeps_the_known_list(reader, monkeypatch):
    monkeypatch.setattr(I, "_cache", (time.monotonic(), list(APPS)))
    reader["apps"] = [I.App(name="Shortcut", launch="C:/x.lnk", kind="path")]
    assert I.catalog(refresh=True) == APPS
    reader["apps"] = []
    assert I.catalog(refresh=True) == APPS


def test_a_broken_saved_list_is_read_again(reader):
    I.STORE.write_text("{broken", encoding="utf-8")
    assert I.catalog() == NEW


def test_a_program_installed_later_is_still_found(reader, monkeypatch):
    monkeypatch.setattr(I, "_cache", (time.monotonic() - I.MISS_REREAD_S - 1, list(APPS)))
    assert I.find("blender").name == "Blender"


def test_a_model_that_keeps_failing_rests_longer_and_recovers():
    rests = [model_health.failed("gemini-x", 1800) for _ in range(4)]
    assert rests == [1800, 3600, 7200, 7200]
    assert model_health.doubtful("gemini-x")
    model_health.answered("gemini-x")
    assert not model_health.doubtful("gemini-x")


def test_one_slip_of_a_working_model_does_not_make_it_doubtful():
    model_health.answered("gemini-x")
    model_health.failed("gemini-x", 1800)
    assert not model_health.doubtful("gemini-x")
    model_health.failed("gemini-x", 1800)
    assert model_health.doubtful("gemini-x")


def test_only_one_doubtful_model_is_tried_before_the_others():
    for name in ("gemini-a", "gemini-c"):
        model_health.failed(name, 1800)
    assert model_health.arrange(["gemini-a", "gemini-b", "gemini-c", "gemini-d"]) == [
        "gemini-a", "gemini-b", "gemini-d", "gemini-c"]


def test_rests_survive_a_restart_but_not_a_new_key(monkeypatch):
    monkeypatch.setattr(gemini, "api_key", lambda refresh=False: "one")
    monkeypatch.setattr(gemini, "_cooldown", {})
    model_health.open_for("one")
    gemini.rest_unavailable("gemini-x")
    monkeypatch.setattr(gemini, "_cooldown", {})
    monkeypatch.setattr(model_health, "_state", None)
    monkeypatch.setattr(gemini, "_recalled", False)
    assert gemini._cooling("gemini-x")
    assert "one" not in json.loads(model_health.STORE.read_text(encoding="utf-8"))["key"]
    assert model_health.open_for("two") == {}


def test_after_a_slow_failure_the_proven_model_is_next(monkeypatch):
    model_health.answered("gemini-lite")
    asked = []

    def fake(model, system, turns, decls, timeout_ms=40_000):
        asked.append(model)
        if model != "gemini-lite":
            raise RuntimeError("504 DEADLINE_EXCEEDED")
        return {"text": "ok", "calls": []}

    monkeypatch.setattr(brain, "_ask_gemini", fake)
    monkeypatch.setattr(gemini, "api_key", lambda refresh=False: "k")
    monkeypatch.setattr(gemini, "_cooldown", {})
    monkeypatch.setattr(gemini, "_provider_rungs", lambda smart: [])
    monkeypatch.setattr(gemini, "usable_rungs", lambda ladder: ["gemini-a", "gemini-b", "gemini-lite"])
    assert brain.ask("s", [], None, alone=False)["text"] == "ok"
    assert asked == ["gemini-a", "gemini-lite"]


def test_a_log_line_after_the_window_is_gone_is_dropped():
    from ui import JarvisUI

    class Gone:
        @property
        def _log_sig(self):
            raise RuntimeError("wrapped C/C++ object of type MainWindow has been deleted")

    face = JarvisUI.__new__(JarvisUI)
    face._win = Gone()
    face.write_log("SYS: bye")
