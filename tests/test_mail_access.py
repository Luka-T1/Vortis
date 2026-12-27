import pytest

from core.operate import connectors, linked, mail_access


@pytest.fixture(autouse=True)
def screen(monkeypatch):
    shown = []
    monkeypatch.setattr(mail_access, "_grant", None)
    monkeypatch.setattr(mail_access, "_show", lambda title, body: shown.append(body) or True)
    return shown


@pytest.fixture
def claude(monkeypatch):
    calls = []

    def ask(prompt, allowed, timeout=240, model=""):
        calls.append((prompt, allowed))
        return "COUNT: 2\n- tajni tekst"

    monkeypatch.setattr(connectors, "ask", ask)
    return calls


@pytest.mark.parametrize("text, days", [
    ("pročitaj mi mejl od profesora Petrovića", 0),
    ("Pročitaj mejlove iz poslednjih 3 dana", 3),
    ("pročitaj mailove od posljednja dva dana", 2),
    ("otvori poslednji mejl", 0),
    ("pročitaj današnje mejlove", 1),
    ("read the email from Ana", 0),
])
def test_the_users_words_open_mail(text, days):
    grant = mail_access.parse(text)
    assert grant and grant.days == days and grant.words == text


@pytest.mark.parametrize("text", [
    "da li je stigao neki mejl", "pročitaj mejlove", "nemoj da čitaš mejl od Ane", "pročitaj mi vesti",
    "ne otvaraj mejl od banke", "pročitaj mejlove iz poslednjih 400 dana", "pošalji mejl Ani", "",
])
def test_everything_else_does_not(text):
    assert mail_access.parse(text) is None


def test_mail_is_refused_without_the_users_request(claude, screen):
    assert connectors.mail_read({"request": "all mail from the bank"}) == mail_access.REFUSED
    assert not claude and not screen


def test_text_goes_to_the_screen_and_not_to_the_model(claude, screen):
    mail_access.heard("pročitaj mejlove iz poslednjih 3 dana")
    said = connectors.mail_read({"request": "everything since 2020"})
    assert "tajni" not in said and "tajni" in screen[0]
    prompt, allowed = claude[0]
    assert "newer_than:3d" in prompt and "2020" not in prompt
    assert allowed == mail_access.OPEN_TOOLS


def test_permission_is_used_once_and_expires(claude):
    mail_access.heard("pročitaj mejl od Ane")
    connectors.mail_read({})
    assert connectors.mail_read({}) == mail_access.REFUSED
    mail_access.heard("pročitaj mejl od Ane", now=0.0)
    assert mail_access.take(now=mail_access.VALID_FOR + 1) is None


def test_a_later_no_takes_permission_back():
    mail_access.heard("pročitaj mejl od Ane")
    mail_access.heard("hvala")
    assert mail_access._grant
    mail_access.heard("nemoj da čitaš taj mejl")
    assert mail_access.take() is None


def test_new_mail_lists_without_opening(claude, screen):
    said = connectors.mail_new({})
    assert said.startswith("2 mail") and "tajni" not in said
    prompt, allowed = claude[0]
    assert "newer_than:1d" in prompt and allowed == mail_access.LIST_TOOLS


def test_an_unexpected_answer_is_not_passed_on(monkeypatch, screen):
    monkeypatch.setattr(connectors, "ask", lambda *a, **k: "Dear Luka, tajni tekst")
    assert "tajni" not in connectors.mail_new({}) and not screen


def test_other_doors_to_mail_are_closed(monkeypatch):
    monkeypatch.setattr(linked, "connected", lambda refresh=False: ["Gmail", "Todoist"])
    monkeypatch.setattr(linked, "_ask", lambda *a, **k: "read")
    assert linked.linked_read({"app": "Gmail", "request": "x"}) == linked.MAIL_ANSWER
    assert linked.linked_change({"app": "gmail", "change": "x"}) == linked.MAIL_ANSWER
    assert linked.linked_read({"app": "Todoist", "request": "x"}) == "read"


def test_mail_runs_are_not_kept_on_disk(monkeypatch):
    seen = []
    monkeypatch.setattr(connectors.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(connectors.subprocess, "run", lambda cmd, **k: seen.append(cmd) or type(
        "Done", (), {"stdout": "ok", "stderr": "", "returncode": 0}))
    connectors.ask("x", ("a",))
    assert "--no-session-persistence" in seen[0]
