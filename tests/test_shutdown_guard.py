import pytest

from core.shutdown_guard import Heard


@pytest.mark.parametrize("text", ["Jarvis, shut down", "ugasi se", "Laku noć Jarvis", "goodbye", "isključi aplikaciju"])
def test_spoken_request_allows_shutdown(text):
    h = Heard()
    h.add(text, now=100.0)
    assert h.asked_to_quit(now=110.0)


@pytest.mark.parametrize("text", ["in Nord, in Ost, in Süd, in West", "Open Gmail on your display", ""])
def test_background_speech_does_not(text):
    h = Heard()
    h.add(text, now=100.0)
    assert not h.asked_to_quit(now=101.0)


def test_old_request_expires():
    h = Heard(window=90)
    h.add("shut down", now=0.0)
    assert not h.asked_to_quit(now=200.0)


def test_typing_needs_a_request_to_type():
    from core.shutdown_guard import Heard

    for said, ok in (("Koliko je sati?", False), ("Koji je glavni grad Francuske", False), ("ukucaj zdravo svima", True),
                     ("Otvori Notepad i napiši spisak", True), ("type hello world", True)):
        h = Heard()
        h.add(said, 100.0)
        assert h.asked_to_type(105.0) is ok, said
        assert h.asked_to_type(100.0 + h.window + 1) is True
    h = Heard()
    h.add(" uku", 1.0)
    h.add("caj zdravo", 1.2)
    assert h.asked_to_type(2.0)


def test_enter_counts_as_typing_and_other_keys_do_not():
    from core.shutdown_guard import types

    assert types({"action": "press_key", "value": "Enter"}) and types({"action": "type text"}) and types({"action": "enter"})
    assert not types({"action": "press_key", "value": "space"}) and not types({"action": "volume_up"})
