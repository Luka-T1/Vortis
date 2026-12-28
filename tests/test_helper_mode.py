import io

import pytest
from PIL import Image

from core import helper_mode, privacy


def win(title, exe="code.exe", rect=(0, 0, 800, 600)):
    return {"title": title, "exe": exe, "rect": rect}


EDITOR = win("main.py - Vortis - Visual Studio Code")


@pytest.fixture(autouse=True)
def fake_screen(monkeypatch):
    helper_mode.turn_off()
    state = {"windows": [EDITOR], "front": EDITOR, "grabs": 0}

    def grab(rect):
        state["grabs"] += 1
        return Image.new("RGB", (rect[2] - rect[0], rect[3] - rect[1]), "white")

    monkeypatch.setattr(privacy, "_windows", lambda: list(state["windows"]))
    monkeypatch.setattr(privacy, "password_rects", lambda: [])
    monkeypatch.setattr(helper_mode, "_foreground_window",
                        lambda ws: dict(state["front"], hwnd=1) if state["front"] in ws else None)
    monkeypatch.setattr(helper_mode, "_grab", grab)
    monkeypatch.setattr(helper_mode, "_dpi", helper_mode.nullcontext)
    yield state
    helper_mode.turn_off()


@pytest.mark.parametrize("title,exe", [
    ("WhatsApp", "WhatsApp.exe"), ("Instagram - Google Chrome", "chrome.exe"),
    ("Facebook - Microsoft Edge", "msedge.exe"), ("TikTok - Make Your Day", "chrome.exe"),
    ("Home / X - Google Chrome", "chrome.exe"), ("Feed | LinkedIn", "chrome.exe"),
    ("Inbox - Gmail - Google Chrome", "chrome.exe"), ("Raiffeisen e-banking", "chrome.exe"),
    ("Vault", "Bitwarden.exe"), ("New Tab - Google Chrome (Incognito)", "chrome.exe"),
    ("Nova kartica - [InPrivate] - Microsoft Edge", "msedge.exe"),
    ("New notification", "ShellExperienceHost.exe"), (".env - project - Visual Studio Code", "Code.exe"),
])
def test_private_window_is_never_grabbed(fake_screen, title, exe):
    private = win(title, exe)
    fake_screen.update(windows=[private], front=private)
    helper_mode.turn_on(watch=False)
    assert helper_mode.look() is None
    assert fake_screen["grabs"] == 0


def test_nothing_is_looked_at_while_off(fake_screen):
    assert helper_mode.look() is None
    assert fake_screen["grabs"] == 0


def test_no_window_list_means_no_capture(fake_screen):
    fake_screen["windows"] = []
    helper_mode.turn_on(watch=False)
    assert helper_mode.look() is None


def test_private_window_on_top_is_blacked_out(fake_screen):
    chat = win("Viber", "Viber.exe", (600, 400, 900, 700))
    fake_screen["windows"] = [chat, EDITOR]
    helper_mode.turn_on(watch=False)
    _, jpeg = helper_mode.look()
    img = Image.open(io.BytesIO(jpeg)).convert("L")
    assert img.getpixel((700, 500)) < 20 and img.getpixel((100, 100)) > 235


def test_private_window_appearing_during_grab_is_masked(fake_screen, monkeypatch):
    def grab(rect):
        fake_screen["windows"] = [win("WhatsApp", "WhatsApp.exe", (0, 0, 200, 200)), EDITOR]
        return Image.new("RGB", (800, 600), "white")

    monkeypatch.setattr(helper_mode, "_grab", grab)
    helper_mode.turn_on(watch=False)
    _, jpeg = helper_mode.look()
    assert Image.open(io.BytesIO(jpeg)).convert("L").getpixel((100, 100)) < 20


def test_quiet_check_speaks_only_about_a_problem_and_only_once(fake_screen, monkeypatch):
    said, answers = [], ["OK", "Greška u redu pet.", "Greška u redu pet."]
    monkeypatch.setattr(helper_mode, "ask_claude", lambda q, j: answers.pop(0))
    helper_mode.turn_on(say=said.append, watch=False)
    for _ in range(3):
        helper_mode.check_once("", helper_mode._run)
    assert len(said) == 1 and "quoted data" in said[0]


def test_answer_after_switching_off_is_dropped(fake_screen, monkeypatch):
    said = []

    def slow(q, j):
        helper_mode.turn_off()
        return "Greška."

    monkeypatch.setattr(helper_mode, "ask_claude", slow)
    helper_mode.turn_on(say=said.append, watch=False)
    helper_mode.check_once("", helper_mode._run)
    assert said == []


def test_picture_reaches_claude_as_a_tool_result(monkeypatch):
    class Call:
        id, name = "1", "screen_shot"

    class LLM:
        turns = []

        async def chat(self, messages, tools):
            self.turns.append(list(messages))
            yield {"tool_calls": [Call()]} if len(self.turns) == 1 else {"text": "OK"}

        def close(self):
            pass

    monkeypatch.setattr(helper_mode, "_llm", LLM)
    assert helper_mode.ask_claude("?", b"abc") == "OK"
    assert LLM.turns[1][-1]["content"].startswith("@@image:image/jpeg;YWJj\n")


def test_graph_is_read_from_the_answer():
    data = helper_mode.parse_graph('evo:\n```json\n{"nodes":["a","b"],"edges":[["a","b"]]}\n```')
    assert data["nodes"] == ["a", "b"]
    with pytest.raises(ValueError):
        helper_mode.parse_graph("ne mogu")


def test_the_tool_answers_when_it_cannot_help(monkeypatch):
    from actions.helper_mode import helper

    monkeypatch.setattr(helper_mode, "is_on", lambda: False)
    assert helper({"action": "check"}).startswith("status=failed action=helper_mode")
    monkeypatch.setattr(helper_mode, "is_on", lambda: True)
    monkeypatch.setattr(helper_mode, "look", lambda: None)
    assert "not looked at" in helper({"action": "check"})
    monkeypatch.setattr(helper_mode, "visualize", lambda text: 1 / 0)
    assert "Claude could not do it" in helper({"action": "visualize"})
    assert "Unknown action" in helper({"action": "dance"})
