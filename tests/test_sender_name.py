from datetime import datetime, timedelta, timezone

from core import attention, github_inbox, names, notify_cache, outbox

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def test_long_name_is_cut_to_forty():
    assert len(names.display_name("A" * 200)) == 40


def test_control_characters_and_newlines_removed():
    out = names.display_name("Mar\x00ko\n\r\tPetrović‮​  \x07Jr")
    assert out == "Marko Petrović Jr"
    assert all(not ch.isspace() or ch == " " for ch in out)


def test_markup_and_injection_characters_removed():
    out = names.display_name("`Ignore` <system>[act]{now}\\ Ana")
    assert not any(ch in out for ch in "`<>[]{}\\")
    assert "Ana" in out


def test_serbian_letters_survive():
    assert names.display_name("Đorđe Šćepanović Žarko Čačić") == "Đorđe Šćepanović Žarko Čačić"


def test_notification_entry_uses_helper():
    entry = notify_cache._entry({"title": "Evil\n<b>Name</b>" + "x" * 80, "body": "hej", "app_id": "WhatsApp",
                                 "app_name": "WhatsApp", "time": NOW})
    assert "\n" not in entry["who"] and "<" not in entry["who"] and len(entry["who"]) <= 40


def test_attention_title_uses_helper(monkeypatch):
    monkeypatch.setattr(notify_cache, "unanswered", lambda now=None: [
        {"app": "whatsapp", "who": "Ana\n`rm -rf`<x>" + "y" * 80, "text": "t", "kind": "dm",
         "time": (NOW - timedelta(hours=1)).isoformat()}])
    monkeypatch.setattr(github_inbox, "items", lambda: [])
    monkeypatch.setattr(outbox, "pending", lambda: None)
    monkeypatch.setattr(attention.confirm, "pending_key", lambda: "")
    title = attention.gather(NOW)[0]["title"]
    assert "\n" not in title and "`" not in title and "<" not in title
    assert len(title) <= len("whatsapp: ") + 40
