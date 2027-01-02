import json
from datetime import datetime, timedelta, timezone

import pytest

from core import notify_cache as nc

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def raw(app_id="WhatsApp", name="WhatsApp", title="Marko", body="gde si", minutes=5, nid="1"):
    return {"id": nid, "app_id": app_id, "app_name": name, "title": title, "body": body,
            "time": NOW - timedelta(minutes=minutes)}


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(nc, "CACHE", tmp_path / "notify_cache.jsonl")
    monkeypatch.setattr(nc, "available", lambda: True)
    monkeypatch.setattr(nc, "_access", lambda: "allowed")
    nc._spoken.clear()
    nc.bind(None)
    yield


def feed(monkeypatch, items):
    monkeypatch.setattr(nc, "_raw", lambda: items)


def test_access_denied_returns_settings_path(monkeypatch):
    monkeypatch.setattr(nc, "_access", lambda: "denied")
    feed(monkeypatch, [raw()])
    result = nc.poll(NOW, 0)
    assert "Privatnost i bezbednost > Obaveštenja" in result
    assert not nc.CACHE.exists()


def test_access_error_is_unavailable(monkeypatch):
    def boom():
        raise OSError("no identity")

    monkeypatch.setattr(nc, "_access", boom)
    assert nc.poll(NOW, 0) == nc.UNAVAILABLE


def test_non_target_apps_ignored(monkeypatch):
    feed(monkeypatch, [raw("Slack", "Slack"), raw("Microsoft.Teams", "Teams", nid="2"),
                       raw("chrome", "Google Chrome", "News", "Breaking story", nid="3")])
    assert nc.poll(NOW, 0) == "ok:0"
    assert nc.load(NOW) == []


def test_browser_only_instagram_and_linkedin(monkeypatch):
    feed(monkeypatch, [raw("chrome", "Google Chrome", "www.instagram.com", "ana sent you a message", nid="a"),
                       raw("msedge", "Microsoft Edge", "LinkedIn", "Ivan messaged you", nid="b"),
                       raw("chrome", "Google Chrome", "shop.example", "sale", nid="c")])
    nc.poll(NOW, 0)
    apps = sorted(i["app"] for i in nc.load(NOW))
    assert apps == ["instagram", "linkedin"]


def test_text_truncated_and_stored_locally_only(monkeypatch):
    feed(monkeypatch, [raw(body="x" * 300)])
    nc.poll(NOW, 0)
    item = nc.load(NOW)[0]
    assert len(item["text"]) == 80
    assert set(item) >= {"app", "who", "text", "time"}


def test_purge_older_than_24h_on_write_and_read(monkeypatch):
    old = {"key": "old", "app": "whatsapp", "who": "A", "text": "t", "kind": "dm",
           "time": (NOW - timedelta(hours=25)).isoformat()}
    keep = {"key": "keep", "app": "whatsapp", "who": "B", "text": "t", "kind": "dm",
            "time": (NOW - timedelta(hours=23)).isoformat()}
    nc.CACHE.write_text("\n".join(json.dumps(i) for i in (old, keep)) + "\n", encoding="utf-8")
    assert [i["key"] for i in nc.load(NOW)] == ["keep"]
    assert "old" not in nc.CACHE.read_text(encoding="utf-8")
    nc.CACHE.write_text(json.dumps(old) + "\n", encoding="utf-8")
    feed(monkeypatch, [raw(nid="n")])
    nc.poll(NOW, 0)
    keys = [i["key"] for i in nc.load(NOW)]
    assert "old" not in keys and len(keys) == 1


def test_old_notifications_not_cached(monkeypatch):
    feed(monkeypatch, [raw(minutes=60 * 30)])
    nc.poll(NOW, 0)
    assert nc.load(NOW) == []


def test_kind_heuristic(monkeypatch):
    feed(monkeypatch, [raw(title="Marko", body="gde si", nid="1"),
                       raw(title="Fakultet", body="Petar: ispit sutra", nid="2"),
                       raw(title="Shop", body="Velika akcija 50% popust", nid="3"),
                       raw("chrome", "Chrome", "instagram.com", "ana started following you", nid="4")])
    nc.poll(NOW, 0)
    kinds = {i["key"].split("|")[-1]: i["kind"] for i in nc.load(NOW)}
    assert kinds == {"1": "dm", "2": "group", "3": "promo", "4": "other"}


def test_important_announced_and_rate_limited(monkeypatch):
    lines = []
    nc.bind(lambda text, speak: lines.append((text, speak)))
    feed(monkeypatch, [raw(nid="1"), raw(title="Jovan", body="javi se", nid="2")])
    nc.poll(NOW, 1000.0)
    assert [s for _, s in lines] == [True, False]
    assert "Marko" in lines[0][0]
    feed(monkeypatch, [raw(title="Ana", body="ej", nid="3")])
    nc.poll(NOW, 1000.0 + nc.SPEAK_GAP + 1)
    assert lines[-1][1] is True


def test_group_and_promo_not_announced(monkeypatch):
    lines = []
    nc.bind(lambda text, speak: lines.append(text))
    feed(monkeypatch, [raw(title="Grupa", body="Petar: ispit", nid="1"), raw(title="X", body="akcija", nid="2")])
    nc.poll(NOW, 0)
    assert lines == []


def test_duplicates_not_stored_twice(monkeypatch):
    feed(monkeypatch, [raw()])
    nc.poll(NOW, 0)
    nc.poll(NOW, 1)
    assert len(nc.load(NOW)) == 1


def test_mark_answered(monkeypatch):
    feed(monkeypatch, [raw(title="Marko Marković")])
    nc.poll(NOW, 0)
    assert len(nc.unanswered(NOW)) == 1
    assert nc.mark_answered("marko", NOW) == 1
    assert nc.unanswered(NOW) == []


def test_read_failure_is_logged(monkeypatch, caplog):
    def boom():
        raise ModuleNotFoundError("winrt.windows.applicationmodel")
    monkeypatch.setattr(nc, "_raw", boom)
    with caplog.at_level("ERROR", logger="vortis.notify"):
        assert nc.poll(NOW, 0.0) == nc.UNAVAILABLE
    assert "applicationmodel" in caplog.text


def test_access_failure_is_logged(monkeypatch, caplog):
    def boom():
        raise OSError("listener")
    monkeypatch.setattr(nc, "_access", boom)
    with caplog.at_level("ERROR", logger="vortis.notify"):
        assert nc.check_access() == "unavailable"
    assert "listener" in caplog.text


@pytest.mark.parametrize("app_id,name,title,body,app,kind", [
    ("Chrome", "Google Chrome", "Ana Ilic", "Re: rok za projekat\nmail.google.com", "gmail", "dm"),
    ("Opera", "Opera", "X", "Marko replied to your post\nx.com", "x", "dm"),
    ("Chrome", "Google Chrome", "Facebook", "Jelena je označila vas na fotografiji\nfacebook.com", "facebook", "dm"),
    ("Chrome", "Google Chrome", "Facebook", "Petar likes your photo. liked\nfacebook.com", "facebook", "other"),
    ("Chrome", "Google Chrome", "Gmail", "50% off newsletter\nmail.google.com", "gmail", "promo"),
])
def test_social_and_gmail_toasts_are_classified(app_id, name, title, body, app, kind):
    entry = nc._entry(raw(app_id=app_id, name=name, title=title, body=body))
    assert entry["app"] == app and entry["kind"] == kind


def test_unrelated_browser_toast_is_ignored():
    assert nc._entry(raw(app_id="Chrome", name="Google Chrome", title="Build", body="done\nexample.org")) is None


def test_last_poll_records_seen_and_kept(monkeypatch):
    feed(monkeypatch, [raw("Slack", "Slack"), raw(nid="2")])
    assert nc.poll(NOW, 0) == "ok:1"
    assert nc.LAST["seen"] == 2 and nc.LAST["kept"] == 1 and nc.LAST["result"] == "ok:1"


def test_denied_poll_is_recorded(monkeypatch):
    monkeypatch.setattr(nc, "_access", lambda: "denied")
    nc.poll(NOW, 0)
    assert nc.LAST["result"] == nc.DENIED


def test_watch_tick_logs_poll_errors(monkeypatch, caplog):
    from core import localwatch

    def boom():
        raise RuntimeError("poll exploded")

    monkeypatch.setattr(nc, "poll", boom)
    monkeypatch.setattr(localwatch.agenda, "tick", lambda: 0)
    from core import social_queue

    monkeypatch.setattr(social_queue, "tick", lambda: False)
    with caplog.at_level("ERROR"):
        localwatch._tick(lambda text, speak: None)
    assert "poll exploded" in caplog.text


@pytest.mark.parametrize("title, body", [("Sale", "gde si"), ("Saša", "transakcija je prošla"),
                                         ("Ana", "Reakcija je super"), ("Ana", "I was offered the job")])
def test_people_are_not_taken_for_adverts(title, body):
    assert nc._kind("whatsapp", title, body) == "dm"


@pytest.mark.parametrize("body", ["50% off newsletter", "Velika akcija", "Popusti do 50%", "Promocija!", "Big sale today"])
def test_adverts_are_still_adverts(body):
    assert nc._kind("gmail", "Shop", body) == "promo"


def test_answer_marks_only_that_person_in_that_app(monkeypatch):
    feed(monkeypatch, [raw(title=t, nid=t) for t in ("Ana", "Ivana", "Marijana", "Ana Jović")]
         + [raw("Discord", "Discord", "Ana", "ej", nid="d"),
            raw("chrome", "Chrome", "Ivana", "mail.google.com ej", nid="g")])
    nc.poll(NOW, 0)
    assert nc.mark_answered("Ana", NOW, app="whatsapp") == 2
    assert sorted((i["app"], i["who"]) for i in nc.unanswered(NOW)) == [
        ("discord", "Ana"), ("gmail", "Ivana"), ("whatsapp", "Ivana"), ("whatsapp", "Marijana")]
    assert nc.mark_answered("ivana@example.com", NOW, app="email") == 1


def test_a_friend_called_sale_is_not_an_advert():
    assert nc._kind("whatsapp", "Petar", "Sale dolazi u 8, ponesi loptu") == "dm"
