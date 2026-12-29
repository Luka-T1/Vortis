import json
import zipfile

import pytest

from core import duet_bridge, instagram_saved as ig, send_guard, social_state, youtube_picks as yt
from plugins import saved_videos as plugin


def garble(text):
    return text.encode("utf-8").decode("latin-1")


def new_entry(code, caption, stamp=1750000000, user="inzenjer", kind="reel"):
    return {"timestamp": stamp, "media": [], "fbid": "1", "label_values": [
        {"label": "URL", "value": f"https://www.instagram.com/{kind}/{code}/", "href": f"https://www.instagram.com/{kind}/{code}/"},
        {"label": "Caption", "value": garble(caption)},
        {"title": "Owner", "dict": [{"title": "", "dict": [
            {"label": "URL", "value": f"https://www.instagram.com/{user}"},
            {"label": "Name", "value": "Neko " * 60}, {"label": "Username", "value": user}]}]}]}


OLD = {"saved_saved_media": [{"title": "stari_autor", "string_map_data": {
    "Sačuvano": {"href": "https://www.instagram.com/p/OLDcode1/", "timestamp": 1600000000}}}]}


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setattr(ig, "PATH", tmp_path / "ig.json")
    monkeypatch.setattr(yt, "PATH", tmp_path / "yt.json")
    monkeypatch.setattr(yt, "_access", {"token": "", "until": 0.0})


@pytest.fixture
def drive(tmp_path):
    folder = tmp_path / "drive"
    folder.mkdir()
    return folder


def put(drive, doc, name="meta-2026-Dec-29-10-00-00"):
    path = drive / name / "instagram-x-2026" / "your_instagram_activity" / "saved" / "saved_posts.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_new_layout_gives_author_caption_and_date():
    row, = ig.parse([new_entry("AbC_12-x", "Šasija od karbona #f1")])
    assert row == {"id": "AbC_12-x", "kind": "reel", "url": "https://www.instagram.com/reel/AbC_12-x/",
                   "author": "inzenjer", "caption": "Šasija od karbona #f1", "saved": 1750000000}


def test_old_layout_has_no_caption_and_any_label_language():
    row, = ig.parse(OLD)
    assert (row["author"], row["caption"], row["saved"], row["kind"]) == ("stari_autor", "", 1600000000, "post")


def test_proper_unicode_is_left_alone():
    assert ig._fix("čekić é") == "čekić é"


@pytest.mark.parametrize("doc", [[], {}, None, "x", 5, [1, None, "a"], [{"label_values": None}], {"a": 1},
                                 [{"label_values": [None, {"dict": 5}, {"label": "URL"}]}]])
def test_odd_documents_give_nothing(doc):
    assert ig.parse(doc) == []


def test_import_reads_folder_and_zip_once(drive):
    put(drive, [new_entry("first111", "a")])
    with zipfile.ZipFile(drive / "instagram-luka.zip", "w") as z:
        z.writestr("your_instagram_activity/saved/saved_posts.json", json.dumps(OLD))
        z.writestr("../evil.txt", "x")
    assert ig.import_new([drive]) == {"files": 2, "new": 2, "total": 2, "bad": 0}
    assert ig.import_new([drive])["new"] == 0
    assert not (drive.parent / "evil.txt").exists()


def test_files_outside_meta_folders_are_not_opened(drive):
    (drive / "private").mkdir()
    (drive / "private" / "saved_posts.json").write_text("[]")
    (drive / "backup.zip").write_bytes(b"x")
    assert ig.find_files([drive]) == []


def test_unfinished_file_is_read_again_later(drive):
    path = put(drive, [])
    path.write_text("[{", encoding="utf-8")
    assert ig.import_new([drive])["bad"] == 1
    path.write_text(json.dumps([new_entry("later222", "b")]), encoding="utf-8")
    assert ig.import_new([drive])["new"] == 1


def test_later_export_keeps_old_posts_and_adds_a_missing_caption(drive):
    put(drive, OLD)
    ig.import_new([drive])
    put(drive, [new_entry("OLDcode1", "sada ima opis", kind="p")], "meta-2027-Jan-05-10-00-00")
    assert ig.import_new([drive])["new"] == 0
    item = ig.load()["items"]["OLDcode1"]
    assert item["caption"] == "sada ima opis" and item["author"] == "stari_autor"


def fill(drive, count=3):
    put(drive, [new_entry(f"code000{n}", f"opis {n}", 1750000000 + n) for n in range(count)])
    ig.import_new([drive])


def answer(prompt):
    posts = json.loads(prompt[prompt.rindex("\n\n[") + 2:])
    return [{"n": p["n"], "topic": "Karbon", "search": "carbon fibre layup", "ideas": ["Ideja <b>"], "skill": "Laminat"}
            for p in posts]


def test_analyse_takes_the_newest_and_sends_only_captions(drive):
    fill(drive)
    seen = []
    rows = ig.analyse(2, ask=lambda p: (seen.append(p), answer(p))[1])
    assert [r["id"] for r in rows] == ["code0002", "code0001"]
    assert "inzenjer" not in seen[0] and "instagram.com" not in seen[0]
    assert rows[0]["ideas"] == ["Ideja b"]
    assert len(ig.waiting()) == 1
    text = ig.report(rows)
    assert "## Karbon" in text and "@inzenjer" in text and "Laminat" in text


@pytest.mark.parametrize("reply", [None, {}, "x", [None], [{"n": 9, "topic": "a"}], [{"n": 1, "topic": ""}], [{"topic": "a"}]])
def test_a_bad_model_answer_leaves_the_posts_waiting(drive, reply):
    fill(drive)
    assert ig.analyse(5, ask=lambda p: reply) == []
    assert len(ig.waiting()) == 3


# ---- YouTube ----

class Reply:
    def __init__(self, body, code=200):
        self.body, self.status_code = body, code

    def json(self):
        return self.body


class Google:
    """A stand-in for the YouTube API with one playlist."""

    def __init__(self):
        self.calls, self.playlist, self.fail = [], None, {}

    def __call__(self, method, url, **kw):
        if url == yt.TOKEN_URL:
            return Reply({"access_token": "T", "expires_in": 3600}, self.fail.get("token", 200))
        name = url.rsplit("/", 1)[1]
        self.calls.append((method, name))
        assert kw["headers"] == {"Authorization": "Bearer T"}
        if (method, name) in self.fail:
            return Reply({}, self.fail[(method, name)])
        if name == "search":
            q = kw["params"]["q"]
            return Reply({"items": [{"id": {"videoId": f"{q[:6]:_<6}{n:05d}"},
                                     "snippet": {"title": "A &amp; B", "channelTitle": "K"}} for n in range(15)]})
        if name == "playlists":
            assert kw["json"]["status"] == {"privacyStatus": "private"}
            self.playlist = []
            return Reply({"id": "PL1"})
        if method == "POST":
            self.playlist.append(kw["json"]["snippet"]["resourceId"]["videoId"])
            return Reply({"id": "x"})
        if self.playlist is None:
            return Reply({}, 404)
        return Reply({"items": [{"contentDetails": {"videoId": v}} for v in self.playlist]})


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(yt, "_http", fake)
    monkeypatch.setattr(yt, "_secret", lambda name: "id")
    monkeypatch.setattr(yt, "_settings", lambda: {yt.TOKEN: "R"})
    return fake


def topics(**counts):
    items = {f"{t}{n}": {"id": f"{t}{n}", "topic": t, "search": t, "saved": n} for t, c in counts.items() for n in range(c)}
    social_state.save(ig.PATH, {"items": items})


def test_suggest_makes_one_private_playlist_and_mixes_topics(google):
    topics(karbon=3, motor=1)
    rows, problem = yt.suggest(2)
    assert problem == "" and {r["topic"] for r in rows} == {"karbon", "motor"}
    assert rows[0]["title"] == "A & B"
    assert google.playlist == [r["id"] for r in rows]
    again, _ = yt.suggest(2)
    assert google.calls.count(("POST", "playlists")) == 1
    assert not {r["id"] for r in rows} & {r["id"] for r in again}


def test_removed_video_lowers_the_topic_and_kept_raises_it(google):
    topics(karbon=2, motor=1)
    rows, _ = yt.suggest(2)
    gone = next(r for r in rows if r["topic"] == "karbon")
    google.playlist.remove(gone["id"])
    data = yt.load()
    yt._refresh(data)
    assert [(r["topic"], r["score"]) for r in yt.taste(data)] == [("motor", 2), ("karbon", -1)]


def test_a_deleted_playlist_is_not_a_vote_and_is_made_again(google):
    topics(karbon=2)
    yt.suggest(1)
    google.playlist = None
    rows, problem = yt.suggest(1)
    assert rows and not problem
    assert all(p["state"] != "removed" for p in yt.load()["picks"].values())
    assert google.calls.count(("POST", "playlists")) == 2


def test_unreadable_playlist_stops_before_judging_or_adding(google):
    topics(karbon=2)
    yt.suggest(1)
    google.fail[("GET", "playlistItems")] = 403
    before = list(google.playlist)
    rows, problem = yt.suggest(1)
    assert rows == [] and "kvota" in problem
    assert google.playlist == before and next(iter(yt.load()["picks"].values()))["state"] == "added"


def test_failed_insert_is_not_recorded(google):
    topics(karbon=2)
    google.fail[("POST", "playlistItems")] = 403
    rows, problem = yt.suggest(1)
    assert rows == [] and problem and yt.load()["picks"] == {}


def test_expired_sign_in_says_what_to_do(google):
    topics(karbon=1)
    yt.suggest(1)
    yt._access.update(token="", until=0)
    google.fail["token"] = 400
    assert "poveži YouTube" in yt.suggest(1)[1]


@pytest.mark.parametrize("method,name", [("DELETE", "playlistItems"), ("POST", "videos/rate"), ("POST", "commentThreads"),
                                         ("POST", "subscriptions"), ("DELETE", "playlists"), ("PUT", "playlists")])
def test_only_reading_and_adding_are_possible(google, method, name):
    with pytest.raises(yt.YouTubeError):
        yt.call(method, name, {})
    assert google.calls == []


def test_no_real_network_or_browser_in_tests():
    with pytest.raises(send_guard.SendBlocked):
        yt._http("GET", yt.API + "search")
    with pytest.raises(send_guard.SendBlocked):
        yt._sign_in()


def test_connect_stores_the_token_and_never_shows_it(monkeypatch):
    import threading

    kept, said, done = {}, [], threading.Event()
    monkeypatch.setattr(yt, "_secret", lambda name: "id")
    monkeypatch.setattr(yt, "_store", lambda **f: kept.update(f))
    yt.connect(lambda t: (said.append(t), done.set()), sign_in=lambda: "TAJNA")
    assert done.wait(5)
    assert kept == {yt.TOKEN: "TAJNA"} and said == ["YouTube je povezan."]
    from core import secretstore
    assert secretstore.is_secret_name(yt.TOKEN)


# ---- plugin ----

def test_read_shows_ideas_and_sends_them_to_duet(drive, monkeypatch):
    fill(drive)
    sent = []
    monkeypatch.setattr(ig, "roots", lambda: [drive])
    monkeypatch.setattr("core.gemini.as_json", lambda p, **k: answer(p))
    monkeypatch.setattr(duet_bridge, "send_to_duet", lambda *a, **k: sent.append((a, k)))
    text = plugin.read(5)
    assert "Poslato Duetu" in text and "## Karbon" in text
    assert sent[0][0][0] == "result" and "## Karbon" in sent[0][0][2]


def test_read_without_an_export_says_where_it_looks(drive, monkeypatch):
    monkeypatch.setattr(ig, "roots", lambda: [drive])
    assert "još nije stigao" in plugin.read(5)


def test_weekly_only_imports_until_switched_on(drive, monkeypatch):
    fill(drive)
    calls = []
    monkeypatch.setattr(ig, "roots", lambda: [drive])
    monkeypatch.setattr(plugin, "read", lambda *a: calls.append("read") or "")
    monkeypatch.setattr(plugin, "_show", lambda *a: None)
    monkeypatch.setattr(yt, "connected", lambda: False)
    plugin.weekly()
    assert calls == []
    assert "nedelje" in plugin.run({"action": "auto_on"})
    plugin.weekly()
    assert calls == ["read"]


@pytest.mark.parametrize("action", ["like", "post", "comment", "save", "follow"])
def test_other_actions_are_refused(action):
    assert "samo ti" in plugin.run({"action": action})


def test_status_and_taste_without_data():
    assert "nijedan izvoz" in plugin.run({})
    assert "Još nema" in plugin.run({"action": "taste"})


def test_export_opens_the_prepared_page(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    opened = []
    monkeypatch.setattr(plugin, "_open", lambda url: opened.append(url) or True)
    assert "potvrdi" in plugin.run({"action": "export"})
    parts = urlsplit(opened[0])
    assert (parts.scheme, parts.hostname) == ("https", "accountscenter.instagram.com")
    assert parse_qs(parts.query) == {
        "source": ["external"], "account_type": ["1"], "import_service": ["GoogleDrive"], "sections[0]": ["IG_SAVED"],
        "format": ["JSON"], "date_range": ["ALL_TIME"], "schedule_frequency": ["ONCE_A_WEEK_FOR_ONE_YEAR"]}
    monkeypatch.setattr(plugin, "_open", lambda url: False)
    assert "nije otvoren" in plugin.run({"action": "export"})


def test_taste_counts_other_networks_when_that_part_exists(monkeypatch):
    import sys
    import types

    import core

    topics(karbon=1)
    monkeypatch.delattr(core, "saved_posts", raising=False)
    monkeypatch.setitem(sys.modules, "core.saved_posts", None)
    assert [(r["topic"], r["saved"]) for r in yt.taste()] == [("karbon", 1)]
    other = types.ModuleType("core.saved_posts")
    other.items = lambda: [{"id": "x:1", "topic": "karbon", "saved": 9}, {"id": "li:2", "topic": "", "saved": 9}]
    monkeypatch.setitem(sys.modules, "core.saved_posts", other)
    assert [(r["topic"], r["saved"], r["last"]) for r in yt.taste()] == [("karbon", 2, 9)]
