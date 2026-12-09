"""Tool-selection fixes taken from MARK 58: install hints, built-in plugin
names, browser close routing, router declarations, wallpaper from words."""
from __future__ import annotations

from pathlib import Path


def test_pip_hint_uses_the_install_name(tmp_path):
    from core import plugin_loader as L
    exc = ModuleNotFoundError("No module named 'cv2'", name="cv2")
    msg = L._load_error(tmp_path / "x.py", tmp_path, exc)
    assert "pip install opencv-python" in msg


def test_a_plugin_named_like_a_core_tool_is_skipped_not_rejected(tmp_path):
    from core import plugin_loader as L
    (tmp_path / "dup.py").write_text(
        'PLUGIN = {"name": "open_app", "description": "dup", "parameters": {"type": "OBJECT", "properties": {}}}\n'
        'def run(parameters, player=None, session_memory=None):\n    return "x"\n', encoding="utf-8")
    notes = []
    reg = L.discover_plugins(tmp_path, {"open_app"}, logger=lambda m: None, notify=notes.append)
    row = [r for r in reg.list_for_ui() if r["file"] == "dup.py"][0]
    assert row["builtin"] and not row["valid"] and notes == []


def test_browser_close_without_own_windows_points_to_close_app(monkeypatch):
    import actions.browser_control as B
    monkeypatch.setattr(B._registry, "has", lambda name=None: False)
    monkeypatch.setattr(B, "_detect_default_browser", lambda: "chrome")
    out = B.browser_control({"action": "close_all"})
    assert out.startswith("status=failed") and "close_app" in out and "chrome" in out
    assert "screen_agent" not in B.TOOL["description"] and "operate" in B.TOOL["description"]


def test_router_drops_duplicate_tool_names():
    from core.router import declarations
    tools = [{"name": "a", "description": "first", "input_schema": {"type": "object", "properties": {}}},
             {"name": "a", "description": "second"}, {"name": "b", "description": "b"}]
    out = declarations(tools)
    assert [d["name"] for d in out] == ["a", "b"] and out[0]["description"] == "first"


def test_wallpaper_from_words_tries_image_results(monkeypatch):
    import actions.desktop as D
    import actions.web_search as W
    from core import outcome
    monkeypatch.setattr(W, "image_results", lambda q, max_results=8: [
        {"image": "ftp://bad"}, {"image": "https://a/1.jpg"}, {"image": "https://a/2.jpg"}])
    tried = []

    def fake(url):
        tried.append(url)
        return outcome.failed("desktop_control", "nope") if url.endswith("1.jpg") else outcome.done("desktop_control")
    monkeypatch.setattr(D, "set_wallpaper_from_url", fake)
    assert not outcome.is_problem(D.set_wallpaper_from_search("mountains"))
    assert tried == ["https://a/1.jpg", "https://a/2.jpg"]
    assert "wallpaper_search" in D.TOOL["parameters"]["properties"]["action"]["enum"]
