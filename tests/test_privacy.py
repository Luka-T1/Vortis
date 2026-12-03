import io

from PIL import Image

from core import privacy


def win(title, rect, exe="chrome.exe"):
    return {"title": title, "exe": exe, "rect": rect}


def test_mail_messengers_and_banks_are_sensitive():
    assert privacy.sensitive(win("Inbox (3) - me@example.com - Gmail - Google Chrome", (0, 0, 10, 10)))
    assert privacy.sensitive(win("Chat", (0, 0, 10, 10), exe="WhatsApp.exe"))
    assert privacy.sensitive(win("Raiffeisen e-banking", (0, 0, 10, 10)))
    assert not privacy.sensitive(win("SKRIPTA_sabloni_zadataka.pdf - Microsoft Edge", (0, 0, 10, 10)))
    assert not privacy.sensitive(win("JARVIS", (0, 0, 10, 10)))


def test_a_sensitive_window_hidden_behind_a_full_window_is_left_alone():
    wins = [win("Skripta.pdf - Edge", (0, 0, 1920, 1080)), win("Inbox - Gmail", (100, 100, 900, 700))]
    assert privacy.sensitive_rects(wins) == []
    wins = [win("Inbox - Gmail", (100, 100, 900, 700)), win("Skripta.pdf - Edge", (0, 0, 1920, 1080))]
    assert privacy.sensitive_rects(wins) == [(100, 100, 900, 700)]


def test_redact_blurs_only_the_private_area(monkeypatch):
    img = Image.new("RGB", (200, 100), "white")
    for x in range(0, 200, 2):
        for y in range(100):
            img.putpixel((x, y), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    monkeypatch.setattr(privacy, "sensitive_rects", lambda: [(110, 10, 190, 90)])
    monkeypatch.setattr(privacy, "password_rects", lambda: [])
    out, n = privacy.redact_screen(buf.getvalue(), origin=(10, 0))
    assert n == 1
    res = Image.open(io.BytesIO(out)).convert("RGB")
    assert res.getpixel((20, 50)) == (0, 0, 0)
    inside = {res.getpixel((x, 50)) for x in range(110, 170)}
    assert len(inside) < 10 and (0, 0, 0) not in inside


def test_screen_with_nothing_private_is_untouched(monkeypatch):
    monkeypatch.setattr(privacy, "sensitive_rects", lambda: [])
    monkeypatch.setattr(privacy, "password_rects", lambda: [])
    assert privacy.redact_screen(b"png", (0, 0)) == (b"png", 0)
