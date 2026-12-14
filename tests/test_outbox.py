import threading
import time

import pytest

from actions import browser_dm, send_message
from core import duet_context, send_guard
from core import confirm, last_utterance, outbox, outcome


class FakePage:
    def __init__(self, url="https://www.instagram.com/direct/t/1/", area="marko.p chat",
                 name="Marko Petrovic", box=True):
        self._url = url
        self.area = area
        self.name = name
        self.box = box
        self.typed = []
        self.pressed = []
        self.clicked = []
        self.visited = []

    def goto(self, url):
        self.visited.append(url)
        return url

    def url(self):
        return self._url

    def read(self, selectors):
        if selectors == browser_dm.LI_NAME:
            return self.name
        return self.area

    def click(self, selector):
        self.clicked.append(selector)
        return True

    def type(self, selector, text):
        if self.box:
            self.typed.append(text)
            self.area += " " + text
        return self.box

    def press(self, key):
        self.pressed.append(key)
        return True


def user_says(text):
    last_utterance.record(text)
    return outbox.answer(text)


@pytest.fixture(autouse=True)
def gate(tmp_path, monkeypatch):
    shown = []
    sent = []
    monkeypatch.setattr(confirm, "_pending", None)
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    monkeypatch.setattr(outbox, "RATE_PATH", tmp_path / "rate.json")
    monkeypatch.setattr(outbox, "STYLE_DIR", tmp_path / "style")
    monkeypatch.setattr(duet_context, "brand_note", lambda: "")
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(outbox, "pause", lambda lo, hi: None)
    monkeypatch.setattr(outbox, "_pending", None)
    monkeypatch.setattr(outbox, "_report", None)

    def sender(to, text, subject=""):
        sent.append((to, text, subject))
        return outcome.done("send_message", to=to, verified=True)

    monkeypatch.setattr(outbox, "_senders", {name: sender for name in outbox.ALIASES})
    yield type("G", (), {"shown": shown, "sent": sent})
    confirm.bind(None, None)


def settle():
    for t in threading.enumerate():
        if t.name == f"confirm-{outbox.KEY}":
            t.join(2)


def test_nothing_is_sent_without_confirmation(gate):
    result = outbox.propose("WhatsApp", "Marko", "vidimo se u 5")
    settle()
    assert result.startswith("status=ask")
    assert gate.sent == []
    assert outbox.pending().text == "vidimo se u 5"
    title, detail = gate.shown[-1]
    assert "Marko" in detail and "WhatsApp" in detail and "vidimo se u 5" in detail


def test_posalji_sends_exactly_once(gate):
    outbox.propose("whatsapp", "Marko", "vidimo se u 5")
    assert user_says("Pošalji").startswith("status=started")
    settle()
    assert gate.sent == [("Marko", "vidimo se u 5", "")]
    assert user_says("pošalji").startswith("status=failed")
    settle()
    assert len(gate.sent) == 1


def test_ne_salji_cancels(gate):
    outbox.propose("whatsapp", "Marko", "tekst")
    assert "declined" in outbox.answer("Ne šalji")
    settle()
    assert gate.sent == []
    assert outbox.pending() is None
    assert user_says("pošalji").startswith("status=failed")
    settle()
    assert gate.sent == []


@pytest.mark.parametrize("said", ["možda", "pošalji ali ne sada", "ne pošalji", "da", ""])
def test_unclear_answers_never_send(gate, said):
    outbox.propose("whatsapp", "Marko", "tekst")
    outbox.answer(said)
    settle()
    assert gate.sent == []


def test_izmeni_loops_and_only_the_final_text_goes(gate):
    outbox.propose("whatsapp", "Marko", "prva verzija")
    edit = outbox.answer("izmeni, neka bude kraće")
    assert "kraće" in edit and "NOT sent" in edit
    settle()
    assert gate.sent == []
    outbox.propose("whatsapp", "Marko", "druga")
    assert len(gate.shown) == 2 and "druga" in gate.shown[-1][1]
    user_says("pošalji")
    settle()
    assert gate.sent == [("Marko", "druga", "")]


def test_rate_limit_blocks_the_eleventh_message_in_an_hour(gate):
    for i in range(outbox.LIMIT):
        assert outbox.propose("whatsapp", "Marko", f"poruka {i}").startswith("status=ask")
        user_says("pošalji")
        settle()
    assert len(gate.sent) == 10
    blocked = outbox.propose("whatsapp", "Marko", "jedanaesta")
    assert blocked.startswith("status=failed") and "limit" in blocked
    assert outbox.pending() is None
    assert outbox.propose("instagram", "marko.p", "druga aplikacija").startswith("status=ask")


def test_rate_limit_is_rechecked_at_send_time(gate):
    outbox.propose("whatsapp", "Marko", "tekst")
    for _ in range(outbox.LIMIT):
        outbox.record_send("whatsapp")
    user_says("pošalji")
    settle()
    assert gate.sent == []


def test_old_messages_leave_the_window(gate):
    now = time.time()
    for _ in range(outbox.LIMIT):
        outbox.record_send("whatsapp", now - outbox.WINDOW - 5)
    assert outbox.rate_left("whatsapp", now) == outbox.LIMIT


@pytest.mark.parametrize("to", ["Marko, Ana", "Marko i Ana", "svi", "a@b.rs; c@d.rs", ""])
def test_bulk_and_empty_recipients_are_refused(gate, to):
    assert outbox.propose("whatsapp", to, "tekst").startswith("status=failed")
    assert gate.shown == []
    assert gate.sent == []


def test_a_busy_gate_leaves_no_draft_behind(gate):
    confirm.request("claude-tokens", "CLAUDE", "", lambda: "ok")
    assert outbox.propose("whatsapp", "Marko", "tekst").startswith("status=failed")
    assert outbox.pending() is None


def test_style_samples_are_offered_when_present(gate, tmp_path):
    folder = tmp_path / "style"
    folder.mkdir()
    (folder / "a.txt").write_text("Ej care, kako si", encoding="utf-8")
    result = outbox.propose("whatsapp", "Marko", "tekst")
    assert "Ej care, kako si" in result
    assert outbox.style_note() != ""


def test_no_style_samples_means_no_note(gate):
    assert outbox.style_note() == ""


def test_instagram_types_nothing_in_the_wrong_conversation(gate):
    page = FakePage(area="somebody.else")
    result = browser_dm.send_instagram("@marko.p", "zdravo", page=page)
    assert result.startswith("status=failed")
    assert page.typed == [] and page.pressed == []


def test_instagram_stops_when_the_page_is_not_a_conversation(gate):
    page = FakePage(url="https://www.instagram.com/accounts/login/", area="marko.p")
    assert browser_dm.send_instagram("marko.p", "zdravo", page=page).startswith("status=failed")
    assert page.typed == []


def test_instagram_sends_in_a_verified_conversation(gate):
    page = FakePage()
    result = browser_dm.send_instagram("marko.p", "zdravo", page=page)
    assert result.startswith("status=done")
    assert page.typed == ["zdravo"] and page.pressed == ["Enter"]
    assert page.visited == ["https://ig.me/m/marko.p"]


def test_instagram_refuses_a_display_name(gate):
    page = FakePage()
    assert browser_dm.send_instagram("Marko Petrović", "zdravo", page=page).startswith("status=failed")
    assert page.visited == []


def test_linkedin_types_nothing_when_the_overlay_is_another_person(gate):
    page = FakePage(url="https://www.linkedin.com/in/marko-p/", area="Jovan Jovanovic")
    result = browser_dm.send_linkedin("https://linkedin.com/in/marko-p", "zdravo", page=page)
    assert result.startswith("status=failed")
    assert page.typed == []


def test_linkedin_sends_in_the_verified_overlay(gate):
    page = FakePage(url="https://www.linkedin.com/in/marko-p/", area="Marko Petrovic")
    result = browser_dm.send_linkedin("https://linkedin.com/in/marko-p", "zdravo", page=page)
    assert result.startswith("status=done")
    assert page.typed == ["zdravo"] and browser_dm.LI_SEND in page.clicked


def test_linkedin_name_only_opens_nothing_to_type(gate, monkeypatch):
    opened = []
    monkeypatch.setattr(browser_dm.webbrowser, "open", lambda url: opened.append(url))
    page = FakePage()
    assert browser_dm.send_linkedin("Marko Petrović", "zdravo", page=page).startswith("status=failed")
    assert page.typed == [] and opened == [browser_dm.LI_MESSAGING]


def test_whatsapp_never_types_blind_without_the_driver(gate, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "plugins._whatsapp_core", None)
    blind = []
    monkeypatch.setattr(send_message, "_desktop_send", lambda *a: blind.append(a) or "x")
    from core import chat_reader
    checked = []
    monkeypatch.setattr(chat_reader, "send_message_to",
                        lambda to, text: checked.append(to) or (False, "chat not confirmed"))
    assert send_message._send_whatsapp("Marko", "zdravo").startswith("status=failed")
    assert blind == [] and checked == ["Marko"]
    monkeypatch.setattr(chat_reader, "send_message_to", lambda to, text: (True, ""))
    assert send_message._send_whatsapp("Marko", "zdravo").startswith("status=done")


def test_registered_senders_cover_the_gated_platforms(monkeypatch):
    monkeypatch.setattr(outbox, "_senders", {})
    send_message._register()
    assert {"whatsapp", "instagram", "linkedin", "email", "telegram"} <= set(outbox._senders)


def test_email_opens_the_draft_only_after_confirmation(gate, monkeypatch):
    opened = []
    monkeypatch.setattr(browser_dm, "_open_url", lambda url: opened.append(url) or True)
    outbox.register("email", browser_dm.send_email)
    outbox.propose("mejl", "ana@example.com", "Dobar dan", "Pitanje")
    settle()
    assert opened == []
    user_says("pošalji")
    settle()
    assert len(opened) == 1 and opened[0].startswith("mailto:ana%40example.com?subject=Pitanje")


def test_email_refuses_a_second_address(gate):
    assert outbox.propose("email", "a@b.rs, c@d.rs", "x").startswith("status=failed")


def test_posts_are_only_prepared(gate, monkeypatch):
    opened = []
    monkeypatch.setattr(browser_dm, "_open_url", lambda url: opened.append(url) or True)
    result = browser_dm.prepare_post("LinkedIn", "Novi projekat")
    assert result.startswith("status=unverified") and "posted=false" in result
    assert opened and opened[0].startswith("https://www.linkedin.com/feed/?shareActive=true&text=")
    assert gate.sent == [] and outbox.pending() is None
    assert browser_dm.prepare_post("twitter", "x").startswith("status=failed")


def test_model_posalji_without_a_spoken_one_does_not_send(gate):
    last_utterance.clear()
    outbox.propose("whatsapp", "Marko", "tekst")
    result = outbox.answer("pošalji")
    assert "Nothing was sent" in result and "status=started" not in result
    settle()
    assert gate.sent == []
    assert outbox.pending() is not None


def test_a_different_spoken_utterance_does_not_authorise_sending(gate):
    outbox.propose("whatsapp", "Marko", "tekst")
    last_utterance.record("kakvo je vreme napolju")
    assert "Nothing was sent" in outbox.answer("pošalji")
    settle()
    assert gate.sent == []


def test_a_stale_spoken_posalji_is_ignored(gate, monkeypatch):
    outbox.propose("whatsapp", "Marko", "tekst")
    last_utterance.record("pošalji", now=time.monotonic() - 31)
    assert "Nothing was sent" in outbox.answer("pošalji")
    assert gate.sent == []


def test_a_fresh_spoken_posalji_sends_once(gate):
    outbox.propose("whatsapp", "Marko", "tekst")
    last_utterance.record("molim te pošalji", now=time.monotonic() - 5)
    assert outbox.answer("pošalji").startswith("status=started")
    settle()
    assert gate.sent == [("Marko", "tekst", "")]


def test_cancel_still_works_without_a_spoken_utterance(gate):
    last_utterance.clear()
    outbox.propose("whatsapp", "Marko", "tekst")
    assert "declined" in outbox.answer("ne šalji")
    assert outbox.pending() is None


def test_corrupt_rate_file_blocks_sending(gate, tmp_path):
    (tmp_path / "rate.json").write_text("{not json", encoding="utf-8")
    blocked = outbox.propose("whatsapp", "Marko", "tekst")
    assert blocked.startswith("status=failed") and "oštećena" in blocked
    assert gate.shown == [] and outbox.pending() is None


def test_rate_file_that_is_not_an_object_blocks_sending(gate, tmp_path):
    (tmp_path / "rate.json").write_text("[1, 2]", encoding="utf-8")
    assert outbox.rate_left("whatsapp") == 0
    assert outbox.propose("whatsapp", "Marko", "tekst").startswith("status=failed")


def test_file_corrupted_after_the_draft_still_blocks_the_send(gate, tmp_path):
    outbox.propose("whatsapp", "Marko", "tekst")
    (tmp_path / "rate.json").write_text("garbage", encoding="utf-8")
    user_says("pošalji")
    settle()
    assert gate.sent == []


def test_missing_rate_file_is_a_fresh_start(gate):
    assert outbox.propose("whatsapp", "Marko", "tekst").startswith("status=ask")


def test_failed_attempts_count_toward_the_limit(gate, monkeypatch):
    def broken(to, text, subject=""):
        raise RuntimeError("nema mreže")

    monkeypatch.setattr(outbox, "_senders", {"whatsapp": broken})
    for i in range(outbox.LIMIT):
        outbox.propose("whatsapp", "Marko", f"poruka {i}")
        user_says("pošalji")
        settle()
    assert outbox.rate_left("whatsapp") == 0
    assert outbox.propose("whatsapp", "Marko", "još jedna").startswith("status=failed")


def test_global_cap_spans_all_platforms(gate):
    for name in ("whatsapp", "instagram"):
        for _ in range(outbox.LIMIT):
            outbox.record_send(name)
    blocked = outbox.propose("linkedin", "Ana", "tekst")
    assert blocked.startswith("status=failed") and "global limit" in blocked
    assert outbox.rate_left("linkedin") == 0


def test_spoken_posalji_after_30_seconds_is_refused(gate):
    outbox.propose("whatsapp", "Marko", "kasnim 10 minuta")
    outbox.pending().created -= outbox.SPOKEN_WINDOW + 1
    result = user_says("pošalji")
    settle()
    assert result.startswith("status=ask") and "CONFIRM" in result
    assert gate.sent == []
    confirm.resolve(True)
    settle()
    assert gate.sent == [("Marko", "kasnim 10 minuta", "")]
