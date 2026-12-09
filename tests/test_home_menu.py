import json
import time
from types import SimpleNamespace

import pytest

from core import home_menu
from core.home_menu import HomeMenu, TEMPLATES
from plugins import main_menu


@pytest.fixture
def menu(tmp_path):
    return HomeMenu(tmp_path / "m.json")


def test_default_is_the_essentials(menu):
    assert menu.labels() == ["CAMERA", "HOLO", "VIEW", "MEMORY", "WEATHER", "AGENDA", "MUSIC", "NOTES"]
    assert "HACKATHONS" not in menu.labels()


def test_add_remove_move(menu):
    assert menu.remove("notes") == "NOTES is off the main menu."
    assert "NOTES" not in menu.labels()
    assert menu.add("tasks", "panel", "tasks", position=1) == "TASKS is on the main menu."
    assert menu.labels()[0] == "TASKS"
    assert "number 3" in menu.move("view", 3) and menu.labels()[2] == "VIEW"
    assert menu.add("google", "url", "google.com").startswith("The main menu is full")
    menu.remove("agenda")
    assert menu.add("google", "url", "google.com").startswith("GOOGLE")
    assert menu.find("google")["target"] == "https://google.com"
    assert menu.remove("nothing").endswith("is not on the main menu.")


def test_replacing_a_label_does_not_duplicate(menu):
    menu.add("weather", "ask", "Will it rain?")
    assert menu.labels().count("WEATHER") == 1
    assert menu.find("weather")["target"] == "Will it rain?"


def test_max_and_last_entry(menu):
    assert len(menu.items()) == 8
    assert "full" in menu.add("extra", "panel", "logger")
    assert len(menu.items()) == 8
    menu.set_items([home_menu.catalog()["VIEW"]])
    assert "at least one" in menu.remove("view")


def test_validation(menu):
    assert "web address" in menu.add("bad", "url", "ftp://x.y")
    assert "web address" in menu.add("bad", "url", "https://a b.c")
    assert "Built-ins" in menu.add("bad", "builtin", "teleport")
    assert "allowed list" in menu.add("bad", "app", "instagram")
    assert "Panels" in menu.add("bad", "panel", "nope")
    assert "sentence" in menu.add("bad", "ask", "x" * 500)
    assert "name" in menu.add("", "ask", "hello")
    assert "one of" in menu.add("bad", "magic", "x")
    assert len(menu.labels()) == 8


def test_labels_are_upper_and_short(menu):
    menu.remove("notes")
    menu.add("a very long label indeed", "ask", "hi")
    assert "A VERY LONG " in menu.labels()


def test_every_template_is_valid():
    for name, t in TEMPLATES.items():
        assert 1 <= len(t["items"]) <= home_menu.MAX, name
        labels = [i["label"] for i in t["items"]]
        assert len(set(labels)) == len(labels), name
        for i in t["items"]:
            assert home_menu.clean(i) == i, (name, i)
            assert i["label"] == home_menu.label_of(i["label"])


def test_apply_every_template(menu):
    for name in TEMPLATES:
        assert menu.apply_template(name).startswith("The main menu is now")
        assert len(menu.items()) <= 8 and all(home_menu.clean(i) for i in menu.items())
    assert "no template" in menu.apply_template("party")


def test_persistence_round_trip(tmp_path):
    a = HomeMenu(tmp_path / "x.json")
    a.apply_template("study")
    a.remove("view")
    a.add("docs", "url", "https://docs.python.org", position=2)
    b = HomeMenu(tmp_path / "x.json")
    assert b.items() == a.items() and b.labels()[1] == "DOCS"


def test_broken_file_falls_back(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("nope", encoding="utf-8")
    assert len(HomeMenu(p).labels()) == 8
    p.write_text(json.dumps([{"label": "ok", "kind": "ask", "target": "hi"},
                             {"label": "bad", "kind": "url", "target": "javascript:1"}]), encoding="utf-8")
    assert HomeMenu(p).labels() == ["OK"]
    p.write_text("[]", encoding="utf-8")
    assert len(HomeMenu(p).labels()) == 8


def test_change_listener(menu):
    seen = []
    menu.on_change(lambda: seen.append(menu.labels()[0]))
    menu.apply_template("maker")
    assert seen == ["INVENTOR"]


def test_run_kinds(menu, monkeypatch):
    sent = []
    win = SimpleNamespace(on_text_command=sent.append)
    assert menu.run("weather", win) == "Asking: Weather."
    time.sleep(0.2)
    assert sent == ["What's the weather today?"]
    assert menu.run("weather", SimpleNamespace(on_text_command=None)) == "The assistant is not connected."
    assert "not on the main menu" in menu.run("zzz", win)
    from core import hud_views

    menu.remove("memory")
    menu.add("tasks", "panel", "tasks")
    assert menu.run("tasks", win) == hud_views.show("tasks")
    from core.operate import apps

    started = []
    monkeypatch.setattr(apps, "launch", lambda a: started.append(a) or "Started.")
    assert menu.run("notes", win) == "Started." and started == [{"name": "notepad"}]
    import webbrowser

    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    menu.remove("agenda")
    menu.add("docs", "url", "https://docs.python.org")
    assert menu.run("docs", win) == "Opening Docs."
    time.sleep(0.2)
    assert opened == ["https://docs.python.org"]


def test_plugin_actions(tmp_path):
    run = main_menu.run
    assert "On the main menu: Camera" in run({"action": "list"})
    assert "study" in run({"action": "templates"})
    assert "study set" in run({"action": "template", "name": "study"})
    assert home_menu.labels()[0] == "FOCUS"
    run({"action": "remove", "label": "view"})
    assert "TV is on the main menu" in run({"action": "add", "label": "tv", "position": 1})
    assert home_menu.labels()[0] == "TV"
    run({"action": "remove", "label": "quiz"})
    assert run({"action": "add", "label": "google", "url": "google.com"}) == "GOOGLE is on the main menu."
    run({"action": "remove", "label": "google"})
    assert "I do not know" in run({"action": "add", "label": "mystery"})
    assert run({"action": "remove", "label": "tv"}) == "TV is off the main menu."
    assert "number 2" in run({"action": "move", "label": "cards", "position": 2})
    assert "Say which place" in run({"action": "move", "label": "cards"})
    assert run({"action": "set", "labels": ["music", "camera"]}) == "The main menu is now: MUSIC, CAMERA."
    assert "I do not know: flux" in run({"action": "set", "labels": ["music", "flux"]})
    assert home_menu.labels() == ["MUSIC", "CAMERA"]
    assert run({"action": "add", "label": "wow", "ask": "Tell me a joke"}).startswith("WOW")
    assert "essentials" in run({"action": "reset"})
    assert len(home_menu.labels()) == 8
    assert run({"action": "dance"}).startswith("Unknown action")


def test_hud_menu_follows_the_file_and_dispatches(monkeypatch):
    from gui import web_hud
    from core.hud_state import STATE

    assert web_hud.main_menu() == home_menu.labels()
    home_menu.apply_template("work")
    assert web_hud.main_menu()[0] == "MAIL"
    ran = []
    monkeypatch.setattr(web_hud, "_bg", lambda fn, *a: ran.append((fn.__name__, a[1:])))
    monkeypatch.setattr(web_hud, "run_builtin", lambda win, name: ran.append(("builtin", name)))
    win = SimpleNamespace(_menu_global=True, _web_feeder=SimpleNamespace(menu=lambda: None))
    web_hud.on_action(win, {"type": "menu", "item": "VIEW"})
    web_hud.on_action(win, {"type": "menu", "item": "MAIL"})
    assert ran == [("builtin", "view"), ("_menu_run", ("MAIL",))]
    STATE.update(toast=None)
