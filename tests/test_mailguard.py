import threading

from core import approval, mailguard


def test_mail_sites_are_recognised():
    assert mailguard.is_mail("https://mail.google.com/mail/u/0/#inbox")
    assert mailguard.is_mail("webmail.example.rs")
    assert not mailguard.is_mail("https://www.google.com")


def test_reading_an_allowed_mailbox_needs_no_click(tmp_path, monkeypatch):
    monkeypatch.setattr(mailguard, "PATH", tmp_path / "m.json")
    assert mailguard.check_action("get_text", "https://mail.google.com/mail/u/0") is None


def test_writing_is_refused_without_a_click(tmp_path, monkeypatch):
    monkeypatch.setattr(mailguard, "PATH", tmp_path / "m.json")
    approval.enable(False)
    msg = mailguard.check_action("smart_click", "https://mail.google.com/mail/u/0", "Send")
    assert msg and "nothing was written" in msg


def test_unlisted_mailbox_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(mailguard, "PATH", tmp_path / "m.json")
    approval.enable(False)
    assert mailguard.check_nav("https://outlook.live.com/mail") is not None
    assert mailguard.check_action("get_text", "https://outlook.live.com/mail") is not None


def test_click_on_screen_approves(tmp_path, monkeypatch):
    monkeypatch.setattr(mailguard, "PATH", tmp_path / "m.json")
    shown = []
    monkeypatch.setattr(approval, "_show", lambda card: shown.append(card))
    approval.enable(True)
    try:
        def click():
            while not shown or shown[-1] is None:
                pass
            approval.answer(shown[-1]["id"], True)

        threading.Thread(target=click, daemon=True).start()
        assert mailguard.check_action("type", "https://mail.google.com/", "draft") is None
        assert shown[-1] is None
    finally:
        approval.enable(False)
