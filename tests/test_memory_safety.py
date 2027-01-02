import json
import os
import threading

import pytest

from actions import background_monitor as bm
from actions import web_search
from memory import memory_manager as mm


@pytest.fixture(autouse=True)
def path(tmp_path, monkeypatch):
    target = tmp_path / "long_term.json"
    monkeypatch.setattr(mm, "MEMORY_PATH", target)
    return target


def stored(path):
    return json.loads(path.read_text(encoding="utf-8"))


def together(jobs):
    threads = [threading.Thread(target=fn, args=args) for fn, args in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)


def test_damaged_memory_is_set_aside_before_a_save(path):
    damaged = '{"relationships": {"sister": {"value": "Jel'
    path.write_text(damaged, encoding="utf-8")
    mm.remember("coffee", "black", "preferences")
    kept = list(path.parent.glob("long_term.json.broken-*"))
    assert [p.read_text(encoding="utf-8") for p in kept] == [damaged]
    assert stored(path)["preferences"]["coffee"]["value"] == "black"


def test_unreadable_memory_is_never_replaced(path, monkeypatch):
    mm.remember("sister", "Jelena", "relationships")
    before = path.read_bytes()

    def locked(self, *a, **k):
        raise PermissionError("in use")

    with monkeypatch.context() as m:
        m.setattr(type(path), "read_text", locked)
        for job in (lambda: mm.remember("coffee", "black", "preferences"), lambda: mm.save_session_summary("x")):
            with pytest.raises(OSError):
                job()
        assert mm.load_memory()["relationships"] == {}
    assert path.read_bytes() == before


def test_parallel_saves_all_survive(path):
    together([(mm.remember, (f"k{i}", "v")) for i in range(20)]
             + [(mm.save_session_summary, (f"s{i}",)) for i in range(5)]
             + [(bm.add_monitor, (f"topic {i}",)) for i in range(5)])
    data = stored(path)
    assert (len(data["notes"]), len(data["sessions"]), len(data["monitors"])) == (20, 5, 5)


def test_interrupted_save_keeps_the_old_memory(path, monkeypatch):
    mm.remember("sister", "Jelena", "relationships")
    real = type(path).write_text

    def cut(self, data, *a, **k):
        real(self, data[:20], *a, **k)
        raise OSError("disk full")

    monkeypatch.setattr(type(path), "write_text", cut)
    with pytest.raises(OSError):
        mm.remember("coffee", "black", "preferences")
    assert stored(path)["relationships"]["sister"]["value"] == "Jelena"


def test_save_works_in_a_folder_that_allows_no_rename(path, monkeypatch):
    mm.remember("sister", "Jelena", "relationships")

    def denied(*a):
        raise PermissionError("sticky folder")

    monkeypatch.setattr(os, "replace", denied)
    mm.remember("coffee", "black", "preferences")
    assert stored(path)["preferences"]["coffee"]["value"] == "black"
    assert [p.name for p in path.parent.glob("long_term*")] == ["long_term.json"]


def test_cyrillic_topics_do_not_collide(path):
    bm.add_monitor("вештачка интелигенција")
    assert bm.add_monitor("роботика") == "Now monitoring: роботика"
    assert bm.list_monitors() == ["вештачка интелигенција", "роботика"]
    assert bm.remove_monitor("Роботика") == "Stopped monitoring: роботика"
    assert bm.list_monitors() == ["вештачка интелигенција"]


@pytest.mark.parametrize("topic, slug", [("SpaceX launches!", "spacex_launches"), ("AI_news 2027", "ai_news_2027")])
def test_ascii_slugs_stay_the_same(topic, slug):
    assert bm._slug(topic) == slug


def test_topic_stored_under_an_older_slug_is_still_known(path):
    path.write_text(json.dumps({"monitors": {"ve_ta_ka_inteligencija": {"topic": "Veštačka inteligencija"}}}),
                    encoding="utf-8")
    assert bm.add_monitor("veštačka inteligencija") == "Already monitoring: Veštačka inteligencija"
    assert bm.remove_monitor("veštačka inteligencija") == "Stopped monitoring: Veštačka inteligencija"
    assert bm.list_monitors() == []


def test_check_keeps_what_changed_while_it_ran(path, monkeypatch):
    bm.add_monitor("robotics")
    bm.add_monitor("weather")

    def news(topic, max_results):
        if topic == "robotics":
            mm.remember("coffee", "black", "preferences")
            bm.add_monitor("space")
            bm.remove_monitor("weather")
        return [{"title": f"News about {topic}"}]

    monkeypatch.setattr(web_search, "_ddg_news", news)
    assert len(bm.check_all()) == 2
    data = stored(path)
    assert data["preferences"]["coffee"]["value"] == "black"
    assert set(data["monitors"]) == {"robotics", "space"}
    assert data["monitors"]["robotics"]["last_hash"] and not data["monitors"]["space"]["last_check"]
    bm.add_monitor("weather")
    assert [a.splitlines()[0] for a in bm.check_all()] == ["[MONITOR_ALERT] space", "[MONITOR_ALERT] weather"]


def test_locked_memory_is_reported_and_does_not_end_the_session(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import pytest

    main = pytest.importorskip("main")

    def locked(update):
        raise PermissionError("in use")

    monkeypatch.setattr(main, "update_memory", locked)
    monkeypatch.setattr("core.hud_views.instead_of", lambda *a: None)
    fc = SimpleNamespace(id="1", name="save_memory", args={"category": "notes", "key": "a", "value": "b"})
    got = asyncio.run(main.JarvisLive._run_tool_call(MagicMock(), fc))
    assert got.response["result"].startswith("Not saved")
