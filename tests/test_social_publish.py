import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from core import send_guard, social_auth as auth, social_publish as pub, social_queue as sq
from plugins import social_queue as plugin


class Reply:
    def __init__(self, code=200, body=None, headers=None):
        self.status_code, self._body, self.headers = code, body, headers or {}

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    for name in ("PATH", "RATE_PATH", "SLOTS_PATH"):
        monkeypatch.setattr(sq, name, tmp_path / f"{name}.json")
    monkeypatch.setattr(sq, "_tokens", {})
    monkeypatch.setattr(sq, "_shown_mem", set())
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.delenv(send_guard.SOCIAL_FLAG, raising=False)
    cfg = {"linkedin_post_token": "li-tok", "linkedin_post_expires": 4e9, "linkedin_post_person": "abc_1",
           "x_post_token": "x-tok", "x_post_expires": 4e9}
    keys = {"X_CLIENT_ID": "xid", "LINKEDIN_CLIENT_ID": "lid", "LINKEDIN_CLIENT_SECRET": "lsecret"}
    monkeypatch.setattr(auth, "_settings", lambda: dict(cfg))
    monkeypatch.setattr(auth, "_store", lambda **f: cfg.update(f))
    monkeypatch.setattr(auth, "_env", lambda name: keys.get(name, ""))
    shown = []
    monkeypatch.setattr(sq, "_show_default", lambda body, text: shown.append(body))
    return type("E", (), {"cfg": cfg, "keys": keys, "shown": shown})


def click(item, sender, **extra):
    current = sq.find(item["id"])
    payload = {"op": "publish", "id": item["id"], "token": sq.issue_token(current)}
    payload.update(extra)
    return sq.handle_click(payload, sender=sender)


def recorder(reply):
    calls = []

    def send(url, headers, body):
        calls.append((url, headers, body))
        if isinstance(reply, Exception):
            raise reply
        return reply
    return calls, send


def test_linkedin_publishes_the_exact_text_once():
    item = sq.create("linkedin", "Zdravo (svete) #f1")[0]
    calls, send = recorder(Reply(201, headers={"x-restli-id": "urn:li:share:123"}))
    result = click(item, send)
    assert result["ok"] and result["url"] == "https://www.linkedin.com/feed/update/urn:li:share:123/"
    url, headers, body = calls[0]
    assert url == "https://api.linkedin.com/v2/ugcPosts" and headers["Authorization"] == "Bearer li-tok"
    assert body["author"] == "urn:li:person:abc_1"
    assert body["specificContent"]["com.linkedin.ugc.ShareContent"]["shareCommentary"]["text"] == "Zdravo (svete) #f1"
    assert sq.list_items() == [] and sq.history()[0]["state"] == "published"
    assert "urn:li:share:123" in sq.render_history()[0]


def test_x_publishes_and_card_shows_the_price():
    item = sq.create("x", "Hello")[0]
    page = sq.render_package()[0]
    assert 'data-sq="publish"' in page and "0,20 $" in page and "Otvori stranicu" in page
    calls, send = recorder(Reply(201, {"data": {"id": "77"}}))
    assert click(item, send)["url"] == "https://x.com/i/status/77"
    assert calls[0][2] == {"text": "Hello"}


def test_a_button_works_once_even_when_clicked_twice_at_the_same_time():
    item = sq.create("x", "Hello")[0]
    token = sq.issue_token(item)
    inside, go, calls, results = threading.Event(), threading.Event(), [], []

    def slow(url, headers, body):
        calls.append(body)
        inside.set()
        go.wait(5)
        return Reply(201, {"data": {"id": "1"}})

    first = threading.Thread(target=lambda: results.append(sq.publish_item(item["id"], token, sender=slow)))
    first.start()
    assert inside.wait(5)
    assert not sq.publish_item(item["id"], token, sender=slow)["ok"]
    assert sq.list_items() == []
    go.set()
    first.join(5)
    assert results[0]["ok"] and len(calls) == 1


@pytest.mark.parametrize("reply", [Reply(403), Reply(401), Reply(429), pub.NotSent("mreža nije dostupna")])
def test_refused_post_stays_in_the_queue(reply):
    item = sq.create("x", "Hello")[0]
    result = click(item, recorder(reply)[1])
    assert not result["ok"] and "Nije objavljeno" in result["message"]
    assert sq.find(item["id"])["state"] == "pending"


@pytest.mark.parametrize("reply", [Reply(500), Reply(302), Reply(408), pub.Unknown("ReadTimeout"), RuntimeError("x")])
def test_unknown_outcome_leaves_the_queue_and_says_so(reply):
    item = sq.create("x", "Hello")[0]
    result = click(item, recorder(reply)[1])
    assert not result["ok"] and "nije poznat" in result["message"]
    assert sq.list_items() == [] and sq.history()[0]["state"] == "unsure"


def test_nothing_leaves_without_a_fresh_local_click_and_the_switch(monkeypatch):
    item = sq.create("x", "Hello")[0]
    calls, send = recorder(Reply(201, {"data": {"id": "1"}}))
    old = sq.issue_token(item)
    sq.edit(item["id"], "Changed")
    assert not click(item, send, token=old)["ok"]
    assert not click(item, send, token="")["ok"]
    assert not click(item, send, source="remote")["ok"]
    monkeypatch.setattr(sq, "RATE_LIMIT", 0)
    assert not click(item, send)["ok"]
    monkeypatch.setattr(sq, "RATE_LIMIT", 10)
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "off")
    assert not click(item, send)["ok"]
    with pytest.raises(pub.NotSent):
        pub.publish(sq.find(item["id"]), send)
    assert calls == [] and sq.find(item["id"])["text"] == "Changed"


def test_the_real_network_is_unreachable_under_tests():
    item = sq.create("x", "Hello")[0]
    result = click(item, None)
    assert not result["ok"] and sq.find(item["id"])
    with pytest.raises(send_guard.SendBlocked):
        auth._post("https://api.x.com/2/oauth2/token", {})


def test_only_plain_text_posts_of_connected_networks_get_the_direct_button(env):
    base = {"platform": "x", "kind": "post", "text": "t", "target": "", "media": ""}
    assert pub.ready(base)
    assert not pub.ready(dict(base, media="C:/a.png"))
    assert not pub.ready(dict(base, kind="reply", target="https://x.com/a/status/1"))
    for net in ("instagram", "facebook", "github"):
        assert not pub.ready(dict(base, platform=net))
    env.cfg.clear()
    assert not pub.ready(base)
    sq.create("x", "Hello")
    page = sq.render_package()[0]
    assert 'data-sq="publish"' not in page and ">Objavi</button>" in page


def test_create_is_all_or_nothing_and_does_not_repeat():
    with pytest.raises(ValueError, match="X:"):
        sq.create("linkedin, x", "a" * 300)
    assert sq.list_items() == []
    assert [i["platform"] for i in sq.create("LinkedIn i X", "Kratko")] == ["linkedin", "x"]
    sq.create("linkedin,x", "Kratko")
    assert len(sq.list_items()) == 2


def test_plan_only_brings_the_card_back_once(env):
    now = datetime.now().astimezone()
    item = sq.create("x", "Hello", when=(now + timedelta(hours=3)).isoformat())[0]
    token = sq.issue_token(item)
    for bad in ("sutra", (now - timedelta(minutes=1)).isoformat(), (now + timedelta(days=800)).isoformat()):
        with pytest.raises(ValueError):
            sq.schedule("1", bad)
    slot = [(now + timedelta(minutes=0)).strftime("%H:%M")]
    assert not sq.tick(now, slots=slot)                    # a slot does not show what is planned for later
    later = now + timedelta(hours=4)
    seen = []
    assert not sq.tick(later, show=lambda *a: 1 / 0, slots=["00:00"])
    assert sq.tick(later, show=lambda body, text: seen.append(body), slots=["00:00"])
    assert "Vreme je za objavu: nacrt 1" in seen[0]
    sq.tick(later, show=lambda body, text: seen.append(body), slots=[later.strftime("%H:%M")])
    assert not any("Vreme je" in body for body in seen[1:])
    assert sq.find(item["id"])["state"] == "pending" and token
    assert not sq.schedule("1", "")["due"]


def test_voice_actions(env):
    out = plugin.run({"action": "draft", "platform": "linkedin", "text": "Tajni tekst"})
    assert "Ništa nije objavljeno" in out and "Tajni tekst" not in out and env.shown
    assert plugin.run({"action": "draft", "platform": "tiktok", "text": "x"}).startswith("Nacrt nije")
    assert plugin.run({"action": "history"}) == "Još ništa nije objavljeno."
    status = plugin.run({"action": "status"})
    assert "LinkedIn: povezan" in status and "li-tok" not in status
    assert "profesionalnih" in plugin.run({"action": "connect", "platform": "instagram"})
    for action in ("publish", "send", "objavi"):
        assert "klik" in plugin.run({"action": action, "item": "1"})
    assert len(sq.list_items()) == 1


def test_expired_x_token_is_refreshed_and_the_new_pair_is_kept(env, monkeypatch):
    env.cfg.update(x_post_expires=10.0, x_post_refresh_token="r1")
    sent = []
    monkeypatch.setattr(auth, "_post", lambda url, data: sent.append((url, data)) or Reply(
        200, {"access_token": "new", "refresh_token": "r2", "expires_in": 7200}))
    assert auth.access_token("x", now=1000.0) == "new"
    assert sent[0][1] == {"grant_type": "refresh_token", "refresh_token": "r1", "client_id": "xid"}
    assert env.cfg["x_post_refresh_token"] == "r2" and env.cfg["x_post_expires"] == 8200.0
    env.cfg.update(linkedin_post_expires=10.0)
    assert not auth.connected("linkedin", 1000.0)
    with pytest.raises(auth.AuthError):
        auth.access_token("linkedin", now=1000.0)


def sign_in(net, monkeypatch, answer):
    """Run the whole flow against the real local server, with the browser played by the test."""
    done, told, opened = threading.Event(), [], []

    def tell(text):
        told.append(text)
        done.set()

    monkeypatch.setattr(auth, "PORT", 0)
    ports = []

    class Server(auth.HTTPServer):
        def __init__(self, *args):
            super().__init__(*args)
            ports.append(self.server_port)

    monkeypatch.setattr(auth, "HTTPServer", Server)
    assert "stranica za prijavu" in auth.connect(net, tell, opener=opened.append)
    query = {k: v[0] for k, v in parse_qs(urlsplit(opened[0]).query).items()}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{ports[0]}/callback"
    with pytest.raises(urllib.error.HTTPError):
        opener.open(base + "?code=evil&state=wrong", timeout=5)
    opener.open(base + answer.format(state=query["state"]), timeout=5).read()
    assert done.wait(10)
    return query, told[0]


def test_x_sign_in_with_pkce(env, monkeypatch):
    env.cfg.clear()
    sent = []
    monkeypatch.setattr(auth, "_post", lambda url, data: sent.append(data) or Reply(
        200, {"access_token": "secret-token", "refresh_token": "r", "expires_in": 7200}))
    query, text = sign_in("x", monkeypatch, "?code=good&state={state}")
    assert query["code_challenge_method"] == "S256" and query["redirect_uri"] == "http://127.0.0.1:8917/callback"
    assert sent[0]["code"] == "good" and sent[0]["code_verifier"] and "client_secret" not in sent[0]
    assert "povezan" in text and "secret-token" not in text and auth.connected("x")


def test_linkedin_sign_in_stores_the_person(env, monkeypatch):
    env.cfg.clear()
    sent = []
    monkeypatch.setattr(auth, "_post", lambda url, data: sent.append(data) or Reply(
        200, {"access_token": "t", "expires_in": 5184000}))
    monkeypatch.setattr(auth, "_get", lambda url, headers: Reply(200, {"sub": "me-1"}))
    _, text = sign_in("linkedin", monkeypatch, "?code=good&state={state}")
    assert "povezan" in text and sent[0]["client_secret"] == "lsecret" and auth.person("linkedin") == "me-1"


def test_refused_sign_in_connects_nothing(env, monkeypatch):
    env.cfg.clear()
    monkeypatch.setattr(auth, "_post", lambda *a: pytest.fail("no exchange without a code"))
    _, text = sign_in("x", monkeypatch, "?error=access_denied&state={state}")
    assert "odbijena" in text and not auth.connected("x")


def test_missing_app_gives_steps_and_opens_nothing(env):
    env.keys.clear()
    out = auth.connect("linkedin", lambda t: None, opener=lambda u: pytest.fail("opened"))
    assert "LINKEDIN_CLIENT_ID i LINKEDIN_CLIENT_SECRET" in out and "http://localhost:8917/callback" in out


def test_tokens_are_stored_as_secrets():
    from core import secretstore

    for net in auth.NETWORKS:
        keys = auth._keys(net)
        assert secretstore.is_secret_name(keys["access"]) and secretstore.is_secret_name(keys["refresh"])


def test_publishing_on_x_can_be_switched_on_alone(tmp_path, monkeypatch):
    keys = tmp_path / "cloud-keys.env"
    keys.write_text("VORTIS_SEND_ENABLED=0\nVORTIS_SOCIAL_SEND=x\n", encoding="utf-8")
    monkeypatch.undo()
    monkeypatch.setattr(send_guard, "ENV_FILES", (keys,))
    for name in (send_guard.FLAG, send_guard.SOCIAL_FLAG):
        monkeypatch.delenv(name, raising=False)
    assert send_guard.social_reason("x") == ""
    for other in ("linkedin", "whatsapp", "discord", "gmail", "instagram", ""):
        assert send_guard.social_reason(other)
    assert send_guard.switch_reason() and send_guard.strict_hands_reason()
    assert send_guard.messaging_reason("whatsapp.exe") and send_guard.hands_reason(windows=[("discord.exe", "chat")])
    keys.write_text("VORTIS_SOCIAL_SEND=whatsapp, discord\n", encoding="utf-8")
    assert all(send_guard.social_reason(n) for n in ("x", "whatsapp", "discord"))


def test_x_switch_opens_the_direct_button_and_not_the_page(monkeypatch):
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "off")
    monkeypatch.setenv(send_guard.SOCIAL_FLAG, "x")
    x, li = sq.create("x,linkedin", "Hello")
    calls, send = recorder(Reply(201, {"data": {"id": "1"}}))
    assert not click(li, send)["ok"] and calls == []
    page = {"op": "open", "id": x["id"], "token": sq.issue_token(sq.find(x["id"]))}
    assert not sq.handle_click(page, opener=lambda u: pytest.fail("opened"))["ok"]
    assert click(x, send)["ok"] and len(calls) == 1
