import pytest

from core import chat_reader as cr

RECT = (0, 0, 1000, 800)


def el(text, left, top, kind="Text", right=None, bottom=None):
    return {"text": text, "type": kind, "left": left, "top": top,
            "right": right or left + 100, "bottom": bottom or top + 20}


def screen(header="Marko Marković"):
    return [
        el("Marko Marković", 20, 120),
        el("Ana", 20, 160),
        el(header, 400, 30),
        el("Jutros 9h?", 420, 200),
        el("09:01", 900, 200),
        el("Može, vidimo se", 600, 260),
        el("Donesi laptop", 420, 320),
        el("Ukucajte poruku", 420, 760, "Edit"),
    ]


def test_analyse_accepts_matching_header_and_orders_messages():
    ok, header, msgs = cr.analyse(screen(), RECT, "marko")
    assert ok and header == "Marko Marković"
    assert msgs == ["Jutros 9h?", "Može, vidimo se", "Donesi laptop"]


def test_analyse_rejects_other_chat():
    ok, header, msgs = cr.analyse(screen("Marija Petrović"), RECT, "Marko")
    assert not ok and msgs == []
    assert header == "Marija Petrović"


def test_sidebar_name_does_not_verify():
    items = [i for i in screen() if i["left"] < 300 or i["text"] != "Marko Marković"]
    items = [i for i in items if not (i["left"] >= 300 and i["top"] < 100)]
    ok, _, _ = cr.analyse(items, RECT, "Marko")
    assert not ok


def test_matches_requires_all_tokens():
    assert cr.matches("Marko Marković", "Marko Markovic")
    assert not cr.matches("Marko Jovanović", "Marko Marković")
    assert not cr.matches("", "Marko")


def test_read_refuses_on_verification_failure(monkeypatch):
    monkeypatch.setattr(cr, "_open_chat", lambda p: object())
    from core import send_guard
    monkeypatch.setattr(send_guard, "ui_reason", lambda: "")
    monkeypatch.setattr(cr, "_collect", lambda w: (screen("Marija"), RECT))
    out = cr.read("Marko")
    assert "nisam mogao da potvrdim" in out and "Jutros" not in out


def test_read_returns_messages(monkeypatch):
    monkeypatch.setattr(cr, "_open_chat", lambda p: object())
    from core import send_guard
    monkeypatch.setattr(send_guard, "ui_reason", lambda: "")
    monkeypatch.setattr(cr, "_collect", lambda w: (screen(), RECT))
    out = cr.read("Marko")
    assert "Donesi laptop" in out and "nacrt" in out


def test_read_without_window(monkeypatch):
    monkeypatch.setattr(cr, "_open_chat", lambda p: None)
    assert "nije otvoren" in cr.read("Marko")


def test_read_refuses_bulk_and_empty():
    assert "samo sa jednom" in cr.read("Marko i Ana")
    assert "nisam razumeo" in cr.read("  ")


def row(text, top, kind="ListItem"):
    return {"text": text, "type": kind, "left": 10, "top": top, "right": 290, "bottom": top + 60}


def test_first_result_prefers_named_row():
    items = [row("Pretraga", 20, "Edit"), row("Marko Petrovic, gde si", 300), row("Ana", 200)]
    assert cr.first_result(items, RECT, "Marko") == (150, 330)


def test_first_result_falls_back_to_top_row():
    items = [row("Grupa fakultet", 260), row("Jelena", 180)]
    assert cr.first_result(items, RECT, "Nikola") == (150, 210)


def test_first_result_ignores_chat_pane_and_search_band():
    items = [row("Marko", 40), {"text": "Marko", "type": "ListItem", "left": 500, "top": 300, "right": 900, "bottom": 340}]
    assert cr.first_result(items, RECT, "Marko") is None


def test_delivered_matches_folded_tail():
    assert cr.delivered(["ok", "Vidimo se u 5, poneću knjigu"], "vidimo se u 5, poneću knjigu")
    assert not cr.delivered(["ok"], "vidimo se")
    assert not cr.delivered(["vidimo se"], "")


def test_send_refuses_when_header_is_someone_else(monkeypatch):
    monkeypatch.setattr(cr, "_open_chat", lambda p: object())
    from core import send_guard
    monkeypatch.setattr(send_guard, "ui_reason", lambda: "")
    monkeypatch.setattr(cr, "_collect", lambda w: ([el("Jelena", 400, 20)], RECT))
    typed = []
    from actions import send_message as sm
    monkeypatch.setattr(sm, "_paste_text", typed.append)
    sent, why = cr.send_message_to("Marko", "zdravo")
    assert not sent and typed == [] and "Jelena" in why
