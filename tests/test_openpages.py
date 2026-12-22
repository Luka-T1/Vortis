from core import openpages, send_guard
import plugins.summarize_quiz as sq


def test_as_address_accepts_only_web_addresses():
    assert openpages.as_address("youtube.com/watch?v=abc") == "https://youtube.com/watch?v=abc"
    assert openpages.as_address("https://example.org/a b") == ""
    assert openpages.as_address("not an address") == ""


def test_screen_address_is_never_read_while_typing_in_other_apps_is_off(monkeypatch):
    called = []
    monkeypatch.setattr(openpages, "open_addresses", lambda **k: called.append(1) or ["https://x.io"])
    monkeypatch.setattr(send_guard, "under_test", lambda: False)
    monkeypatch.setattr(send_guard, "hands_reason", lambda *a, **k: "Blokirano")
    assert sq._screen_url() == "" and called == []


def test_screen_address_is_used_when_allowed(monkeypatch):
    monkeypatch.setattr(openpages, "open_addresses", lambda **k: ["https://youtu.be/abc"] if k.get("may_copy") else [])
    monkeypatch.setattr(send_guard, "under_test", lambda: False)
    monkeypatch.setattr(send_guard, "hands_reason", lambda *a, **k: "")
    assert sq._screen_url() == "https://youtu.be/abc"
