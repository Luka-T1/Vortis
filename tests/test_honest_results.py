import asyncio
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from actions import browser_control, computer_control, file_processor
from core import shopping


def test_ffmpeg_failure_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(file_processor.subprocess, "run", lambda cmd, **k: SimpleNamespace(
        returncode=0 if "-version" in cmd else 1, stdout="", stderr="x\nStream map 'a' matches no streams."))
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"v")
    answer = file_processor._process_video(clip, "extract_audio", {})
    assert answer == "Extract audio failed: Stream map 'a' matches no streams."


def test_focus_window_keeps_the_title_out_of_the_command(monkeypatch):
    seen = {}

    def run(cmd, **kw):
        seen.update(cmd=cmd, env=kw["env"])
        return SimpleNamespace(returncode=0, stdout="False\n", stderr="")

    monkeypatch.setattr(computer_control, "_get_os", lambda: "windows")
    monkeypatch.setattr(computer_control.subprocess, "run", run)
    title = 'x$(calc)"'
    assert "failed" in computer_control._focus_window(title)
    assert not any("calc" in part for part in seen["cmd"]) and seen["env"]["VORTIS_WINDOW_TITLE"] == title


def _session(page, context=None):
    s = browser_control._BrowserSession.__new__(browser_control._BrowserSession)
    s._page, s._context, s.profile_kind, s.browser_name = page, context, "real", "chrome"
    return s


def test_search_keeps_every_character(monkeypatch):
    opened = []

    async def go_to(url):
        opened.append(url)

    s = _session(None)
    s.go_to = go_to
    asyncio.run(s.search("C# R&D c++"))
    assert parse_qs(urlsplit(opened[0]).query)["q"] == ["C# R&D c++"]


def test_unreachable_page_is_a_failure():
    class Page:
        url = "https://old.example/"

        def is_closed(self):
            return False

        async def goto(self, url, **kw):
            raise RuntimeError("net::ERR_NAME_NOT_RESOLVED")

    s = _session(Page(), object())
    assert asyncio.run(s.go_to("https://nowhere.invalid")).startswith("status=failed")


def test_browser_window_closed_by_hand_is_reopened():
    class Closed:
        async def new_page(self):
            raise RuntimeError("Target closed")

    s = _session(None, Closed())
    launches = []

    async def launch():
        if s._context is None:
            launches.append(1)
            s._context = object()
            s._page = "fresh"

    s._launch = launch
    assert asyncio.run(s._get_page()) == "fresh" and launches == [1]


def test_tea_is_not_steak(tmp_path):
    p = tmp_path / "s.json"
    shopping.add(["tea", "crna kafa"], path=p)
    assert shopping.remove(["steak"], path=p) == []
    assert shopping.remove(["kafa 200g"], path=p) == []
    assert shopping.remove(["kafa"], path=p) == ["crna kafa"]


def test_cyrillic_items_are_kept(tmp_path):
    p = tmp_path / "s.json"
    assert shopping.add(["млеко", "хлеб"], path=p) == ["млеко", "хлеб"]
    assert shopping.remove(["млеко"], path=p) == ["млеко"]


def test_csv_reads_filters_and_sorts(tmp_path):
    pytest.importorskip("pandas")
    table = tmp_path / "t.csv"
    table.write_text("name,n\nb,2\na,1\n", encoding="utf-8")
    assert "Rows: 2" in file_processor._process_data(table, "csv", "info", {})
    assert "1 rows match" in file_processor._process_data(table, "csv", "filter", {"column": "n", "value": "2"})
    assert "Sorted" in file_processor._process_data(table, "csv", "sort", {"column": "n"})


def test_lock_screen_uses_the_system_lock(monkeypatch):
    from actions import computer_settings
    from core import away

    calls = []
    monkeypatch.setattr(computer_settings, "_OS", "Windows")
    monkeypatch.setattr(away, "lock_workstation", lambda: calls.append(1) or True)
    computer_settings.lock_screen()
    assert calls == [1]
    monkeypatch.setattr(away, "lock_workstation", lambda: False)
    with pytest.raises(OSError):
        computer_settings.lock_screen()
