"""installed_apps: matching a spoken name to the system's own list of
programs, and open_app refusing names no program has (no web-search
fallback)."""
from __future__ import annotations

import pytest

from core import installed_apps as I

APPS = [
    I.App(name="Calculator", launch="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
          kind="appid", ids=I._ids_of("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")),
    I.App(name="Photos", launch="Microsoft.Windows.Photos_8wekyb3d8bbwe!App",
          kind="appid", ids=I._ids_of("Microsoft.Windows.Photos_8wekyb3d8bbwe!App")),
    I.App(name="Blender 3.6", launch="C:/x/Blender 3.6.lnk", kind="path", ids=I._ids_of("Blender 3.6")),
    I.App(name="Settings", launch="windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel",
          kind="appid", ids=[]),
]


@pytest.fixture
def listed(monkeypatch):
    import time
    monkeypatch.setattr(I, "_cache", (time.monotonic(), list(APPS)))
    monkeypatch.setattr(I, "CACHE_S", 10_000)


def test_ids_drop_hashes_and_noise():
    ids = I._ids_of("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")
    assert "windowscalculator" in ids
    assert not any("8wekyb3d8bbwe" in i for i in ids) and "app" not in ids


@pytest.mark.parametrize("asked,expected", [
    ("calculator", "Calculator"),
    ("CalculatorApp.exe", "Calculator"),
    ("blender", "Blender 3.6"),
    ("system settings", "Settings"),
    ("Photos", "Photos"),
])
def test_find_by_name_shapes(listed, asked, expected):
    app = I.find(asked)
    assert app is not None and app.name == expected


@pytest.mark.parametrize("asked", ["photoshop", "zzqx", "calc"])
def test_no_near_miss_is_taken(listed, asked):
    assert I.find(asked) is None


def test_window_title_line_is_split(listed):
    assert I.find("Blender 3.6 - untitled.blend").name == "Blender 3.6"


def test_find_by_meaning_only_accepts_listed_names(listed, monkeypatch):
    monkeypatch.setattr(I, "_ask_model", lambda prompt: {"name": "Calculator"})
    assert I.find_by_meaning("the maths app").name == "Calculator"
    monkeypatch.setattr(I, "_ask_model", lambda prompt: {"name": "Calculator Pro"})
    assert I.find_by_meaning("the maths app") is None
    monkeypatch.setattr(I, "_ask_model", lambda prompt: None)
    assert I.find_by_meaning("anything") is None


def test_open_app_refuses_an_unlisted_program_without_searching(listed, monkeypatch):
    import actions.open_app as O
    from core import app_launch
    monkeypatch.setattr(O, "_SYSTEM", "Windows")
    monkeypatch.setattr(O.appidentity, "running", lambda *a, **k: [])
    monkeypatch.setattr(I, "_ask_model", lambda prompt: None)
    searched = []
    monkeypatch.setattr(app_launch, "_desktop_search", lambda name: searched.append(name) or True)
    r = O.open_app({"app_name": "zzqx frobnicator"})
    assert r.startswith("status=failed") and "no program called" in r
    assert searched == []


def test_last_resort_search_only_without_a_list(monkeypatch):
    from core import app_launch
    searched = []
    monkeypatch.setattr(app_launch, "_desktop_search", lambda name: searched.append(name) or True)
    monkeypatch.setattr(I, "catalog", lambda refresh=False: list(APPS))
    assert app_launch._last_resort("whatever") is False and searched == []
    monkeypatch.setattr(I, "catalog", lambda refresh=False: [])
    assert app_launch._last_resort("whatever") is True and searched == ["whatever"]


def test_scheme_names_are_startable():
    import actions.open_app as O
    assert O._startable("ms-settings:")
    assert O._startable("spotify:track:1")
