"""'Answer in the language I write': off by default, never over a chosen language, right from the first answer."""
from types import SimpleNamespace as NS

import pytest

from core import language, session_rules as sr
from memory import config_manager as cm
from plugins import session_rules as plugin


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    data = {}
    monkeypatch.setattr(sr, "PATH", tmp_path / "rules.json")
    monkeypatch.setattr(sr, "_listeners", [])
    monkeypatch.setattr(sr, "warm", lambda: None)
    monkeypatch.setattr(cm, "load_api_keys", lambda: data)
    monkeypatch.setattr(cm, "update_config", lambda **k: data.update(k))
    known = {"Wie wird das Wetter morgen in Wien?": "de", "Kakvo je vreme sutra u Novom Sadu?": "sr",
             "Kakvo je vrijeme sutra u Osijeku?": "hr", "ok": "", "Danke": "de"}
    monkeypatch.setattr(language, "written", lambda t: known.get(t, ""))
    monkeypatch.setattr(language, "ready", lambda: True)
    language.reset()
    yield data
    language.reset()


def test_off_until_asked_for():
    text = "Wie wird das Wetter morgen in Wien?"
    assert sr.named(text) == text and sr.language() == "English"


def test_the_first_answer_and_the_session_follow():
    moved = []
    sr.on_change(lambda: moved.append(sr.language()))
    plugin.run({"action": "language", "language": "auto"})
    moved.clear()
    assert sr.named("Wie wird das Wetter morgen in Wien?").endswith("(Answer in German.)")
    assert sr.language() == "German" and moved == ["German"]
    assert sr.named("ok") == "ok" and sr.language() == "German"
    assert sr.named("Kakvo je vreme sutra u Novom Sadu?").endswith("(Answer in Serbian.)")
    assert moved == ["German", "Serbian"]


def test_one_foreign_word_does_not_move_the_conversation():
    plugin.run({"action": "language", "language": "auto"})
    sr.used("Kakvo je vreme sutra u Novom Sadu?")
    sr.used("Danke")
    assert sr.language() == "Serbian"


def test_neighbours_of_serbian_are_serbian():
    plugin.run({"action": "language", "language": "auto"})
    assert sr.used("Kakvo je vrijeme sutra u Osijeku?") == "Serbian"


def test_a_chosen_language_wins(store):
    plugin.run({"action": "language", "language": "auto"})
    plugin.run({"action": "language", "language": "Serbian"})            # this session
    assert sr.used("Wie wird das Wetter morgen in Wien?") == "" and sr.language() == "Serbian"
    plugin.run({"action": "language", "language": "English", "permanent": True})
    assert store["follow_language"] is False and sr.language() == "English"


def test_an_exact_line_is_sent_as_it_is(monkeypatch):
    main = pytest.importorskip("main")
    import asyncio
    from core.basics import service

    sent = []

    async def send(text):
        sent.append(text)

    monkeypatch.setattr(sr, "named", lambda t: t + " NAMED")
    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe",
                        lambda c, loop: NS(result=lambda timeout: asyncio.run(c)))
    app = NS(_loop=1, session=1, _send_text=send)
    main.JarvisLive._send_command(app, "Otvori Spotify")
    main.JarvisLive._send_command(app, service.GIVEN + "„da“")
    assert sent == ["Otvori Spotify NAMED", service.GIVEN + "„da“"]


def test_the_real_identifier():
    pytest.importorskip("py3langid")
    import importlib

    fresh = importlib.import_module("core.language")
    ident = fresh._identifier()
    assert ident.rank("Wie wird das Wetter morgen in Wien?")[0][0] == "de"
    assert ident.rank("Kakvo je vreme sutra u Novom Sadu?")[0][0] == "sr"
