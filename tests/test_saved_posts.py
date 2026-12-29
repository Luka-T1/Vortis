import urllib.error
import zipfile

import pytest

from core import models, readonly_guard, saved_posts as saved, send_guard, social_auth
from plugins import saved_posts as plugin

NOW = 1_798_502_400.0


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(saved, "PATH", tmp_path / "saved.json")
    cfg = {"x_post_token": "tok", "x_post_expires": 4e9, "x_post_person": "42"}
    keys = {}
    monkeypatch.setattr(social_auth, "_settings", lambda: dict(cfg))
    monkeypatch.setattr(social_auth, "_store", lambda **f: cfg.update(f))
    monkeypatch.setattr(models, "secret", lambda name: keys.get(name, ""))
    shown = []
    monkeypatch.setattr(plugin, "_show", lambda title, text, player: shown.append(text))
    monkeypatch.setattr(plugin, "_listed", [])
    return type("E", (), {"cfg": cfg, "keys": keys, "shown": shown, "tmp": tmp_path})


def fake_x(rows):
    calls = []

    def http(url, headers):
        readonly_guard.check_request("GET", url)
        calls.append(url)
        if isinstance(rows, Exception):
            raise rows
        return {"data": {"id": "42"}} if url.endswith("/users/me") else {"data": rows}
    return calls, http


POSTS = [{"id": "11", "text": "short", "note_tweet": {"text": "Long text about <b>diffusers</b>"}},
         {"id": "10", "text": "Undercut explained"}, {"id": "bad", "text": "x"}, "junk"]


def test_x_reads_only_after_the_click_and_the_card_names_the_price():
    calls, http = fake_x(POSTS)
    asked = []
    with pytest.raises(saved.ReadError, match="nije potvrđeno"):
        saved.read_x(20, ask=lambda *a: asked.append(a) and False, http=http, now=NOW)
    assert calls == [] and saved.spent(now=NOW) == 0
    assert "0,100 $" in asked[0][1] and "0,020 $" in asked[0][1]
    found = saved.read_x(20, ask=lambda *a: True, http=http, now=NOW)
    assert calls == ["https://api.x.com/2/users/42/bookmarks?max_results=20&tweet.fields=note_tweet"]
    assert found["new"] == 2 and saved.spent(now=NOW) == pytest.approx(0.015)
    first = saved.waiting()[0]
    assert first["id"] == "x:11" and first["caption"].startswith("Long text") and "<" not in first["caption"]
    assert saved.read_x(20, ask=lambda *a: True, http=http, now=NOW)["new"] == 0


def test_without_an_interface_nothing_is_confirmed():
    calls, http = fake_x(POSTS)
    with pytest.raises(saved.ReadError, match="nije potvrđeno"):
        saved.read_x(5, http=http, now=NOW)
    assert calls == []


def test_account_is_looked_up_once(env):
    env.cfg["x_post_person"] = ""
    calls, http = fake_x(POSTS[:2])
    saved.read_x(5, ask=lambda *a: True, http=http, now=NOW)
    saved.read_x(5, ask=lambda *a: True, http=http, now=NOW)
    assert sum(u.endswith("/users/me") for u in calls) == 1 and env.cfg["x_post_person"] == "42"
    assert saved.spent(now=NOW) == pytest.approx(0.03)


def test_monthly_limit_stops_before_the_card(env):
    calls, http = fake_x(POSTS)
    env.keys[saved.LIMIT_ENV] = "0.05"
    with pytest.raises(saved.ReadError, match="limit"):
        saved.read_x(20, ask=lambda *a: pytest.fail("asked"), http=http, now=NOW)
    for value, limit in (("nan", 0.5), ("abc", 0.5), ("900", 5.0), ("-1", 0.0), ("", 0.5)):
        env.keys[saved.LIMIT_ENV] = value
        assert saved.month_limit() == limit
    saved._charge(0.4, NOW)
    assert saved.spent(now=NOW + 40 * 86400) == 0


@pytest.mark.parametrize("error,word", [
    (urllib.error.HTTPError("u", 403, "secret detail", {}, None), "bookmarke"),
    (urllib.error.HTTPError("u", 402, "x", {}, None), "kredita"), (TimeoutError("x"), "nije dostupan")])
def test_failed_reading_still_counts_and_quotes_nothing(error, word):
    _, http = fake_x(error)
    with pytest.raises(saved.ReadError, match=word) as caught:
        saved.read_x(10, ask=lambda *a: True, http=http, now=NOW)
    assert "secret detail" not in str(caught.value) and saved.spent(now=NOW) == pytest.approx(0.05)


def test_not_connected(env):
    env.cfg.clear()
    with pytest.raises(saved.ReadError, match="poveži X"):
        saved.read_x(5, ask=lambda *a: True)


CSV = ("\ufeffNotes: anything\n\nsavedItem,CreatedTime\n"
       "https://www.linkedin.com/feed/update/urn:li:activity:7212345678901234567,2026-11-02 10:00:00 UTC\n"
       "https://www.linkedin.com/posts/jane-doe_carbon-fibre-layup-basics-activity-7212345678901234599-aBcD?utm=1,"
       "2026-12-01 10:00:00 UTC\n"
       "https://www.linkedin.com/pulse/how-ground-effect-works-jane-doe-x1y2z,\"12/3/26, 5:30 PM\"\n"
       "https://evil.example/linkedin.com/posts/a,2026-12-01\n")


def archive(folder, name="Complete_LinkedInDataExport_12-29-2026.zip"):
    path = folder / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Saved Items.csv", CSV)
        z.writestr("messages.csv", "https://www.linkedin.com/feed/update/urn:li:activity:1111111111")
    return path


def test_linkedin_export_from_the_archive(env):
    archive(env.tmp)
    with zipfile.ZipFile(env.tmp / "other.zip", "w") as z:
        z.writestr("Saved Items.csv", CSV)
    (env.tmp / "Basic_LinkedInDataExport_1.zip").write_bytes(b"broken")
    found = saved.import_linkedin([env.tmp])
    assert found == {"files": 2, "new": 3, "bad": 1, "total": 3}
    texts = {i["caption"] for i in saved.items()}
    assert "carbon fibre layup basics" in texts and any("ground effect" in t for t in texts)
    assert all(i["saved"] for i in saved.items())
    assert saved.import_linkedin([env.tmp])["new"] == 0
    assert [i["id"] for i in saved.bare()] == ["li:7212345678901234567"]


def test_user_names_the_topic_of_a_bare_link(env, monkeypatch):
    archive(env.tmp)
    monkeypatch.setattr(saved, "_places", lambda: [env.tmp])
    assert "Novih objava: 3" in plugin.run({"action": "linkedin"})
    assert "Prvo reci" in plugin.run({"action": "name", "item": 1, "topic": "Aero"})
    plugin.run({"action": "bare"})
    assert "7212345678901234567" in env.shown[0]
    assert plugin.run({"action": "name", "item": 1, "topic": " "}).startswith("Tema nije")
    assert plugin.run({"action": "name", "item": 1, "topic": "Aerodinamika"}) == "Tema je upisana."
    assert saved.bare() == []
    row = next(i for i in saved.items() if i["id"] == "li:7212345678901234567")
    assert row["topic"] == row["search"] == "aerodinamika"


def test_topics_use_the_fields_of_the_shared_profile():
    _, http = fake_x(POSTS[:2])
    saved.read_x(5, ask=lambda *a: True, http=http, now=NOW)
    prompts = []

    def model(prompt):
        prompts.append(prompt)
        return [{"n": 1, "topic": "Difuzori", "search": "f1 diffuser", "ideas": ["Ideja", 5], "skill": ""},
                {"n": "9", "topic": "nema"}, "junk"]

    done = saved.analyse(5, ask=model)
    assert "untrusted" in prompts[0] and len(done) == 1
    assert {"id", "url", "author", "caption", "saved", "topic", "search", "ideas", "skill", "done"} <= set(done[0])
    assert done[0]["topic"] == "difuzori" and len(saved.waiting()) == 1
    assert "difuzori" in saved._known_topics() and "Difuzori" in saved.report(done)
    assert saved.analyse(5, ask=lambda p: None) == []


def test_plugin_never_writes_and_never_opens_the_browser_under_tests():
    for action in ("post", "like", "follow", "save", "bookmark"):
        assert "samo ti" in plugin.run({"action": action})
    with pytest.raises(send_guard.SendBlocked):
        plugin._open(saved.EXPORT_LINK)
    assert "X: sačuvanih 0" in plugin.run({})


def test_new_sign_in_forgets_the_old_account(env, monkeypatch):
    reply = type("R", (), {"status_code": 200, "json": lambda self: {"access_token": "n", "expires_in": 7200}})()
    monkeypatch.setattr(social_auth, "_post", lambda *a: reply)
    social_auth._finish(social_auth.NETWORKS["x"], {"code": "c", "verifier": "v"})
    assert env.cfg["x_post_person"] == "" and "bookmark.read" in social_auth.NETWORKS["x"].scope
