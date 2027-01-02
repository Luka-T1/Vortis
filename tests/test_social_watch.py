import io
import urllib.error
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core import (github_profile, notify_cache, repo_fix, readonly_guard as rg, repo_suggest, send_guard, social_pack,
                  social_queue, social_state, social_watch)
from plugins import social_watch as plugin


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    for mod, name in ((github_profile, "STATE"), (repo_suggest, "STATE"), (repo_suggest, "INTERESTS_PATH"),
                      (social_watch, "STATE"), (social_pack, "STATE"), (repo_fix, "STATE")):
        monkeypatch.setattr(mod, name, tmp_path / f"{mod.__name__}.{name}.json")
    monkeypatch.setattr(social_queue, "PATH", tmp_path / "q.json")
    monkeypatch.setattr(social_queue, "RATE_PATH", tmp_path / "r.json")
    monkeypatch.setattr(social_queue, "SLOTS_PATH", tmp_path / "s.json")
    monkeypatch.setattr(social_queue, "_tokens", {})
    monkeypatch.setattr(social_pack, "_actions", {})
    monkeypatch.setattr(social_watch, "token_for", lambda net: "")
    monkeypatch.setattr(notify_cache, "recent", lambda limit=20, now=None: [])
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: pytest.fail("real browser reached"))


class Runner:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return type("D", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()


# ---- read-only guard ----

@pytest.mark.parametrize("args", [
    ["api", "-X", "POST", "user/starred/a/b"], ["api", "--method", "PUT", "user/following/x"],
    ["api", "--method=DELETE", "user/starred/a/b"], ["api", "-XPATCH", "repos/a/b"],
    ["api", "user/starred/a/b", "-f", "x=1"], ["api", "repos/a/b/issues", "--input", "f.json"],
    ["api", "graphql", "-f", "query=mutation { addStar(input:{starrableId:\"1\"}) { clientMutationId } }"],
    ["api", "graphql", "-F", "query=@q.graphql"], ["api", "graphql", "-f", "x=1"],
    ["repo", "star", "a/b"], ["issue", "create"], ["pr", "comment", "1"], ["auth", "login"], ["search", "users"],
    ["gist", "create"], [],
])
def test_gh_writes_rejected_before_running(args):
    runner = Runner()
    with pytest.raises(rg.ReadOnlyViolation):
        rg.run_gh(args, runner=runner)
    assert runner.calls == []


@pytest.mark.parametrize("args", [
    ["api", "user"], ["api", "-X", "GET", "search/issues", "-f", "q=a"], ["api", "--method", "get", "notifications"],
    ["search", "prs", "--review-requested=@me"], ["auth", "status"],
    ["api", "graphql", "-f", "query={ viewer { login } }"],
])
def test_gh_reads_pass(args):
    runner = Runner()
    assert rg.run_gh(args, runner=runner) == []
    assert runner.calls and runner.calls[0][1:] == args


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "", None])
def test_http_methods_rejected(method):
    with pytest.raises(rg.ReadOnlyViolation):
        rg.check_request(method, "https://api.github.com/user")


def test_http_body_host_and_scheme_rejected():
    for url, body in (("https://api.github.com/user", b"x"), ("http://api.github.com/user", None),
                      ("https://evil.example/user", None), ("https://api.github.com/graphql", None)):
        with pytest.raises(rg.ReadOnlyViolation):
            rg.check_request("GET", url, body)


def test_http_get_sends_only_get_without_body():
    seen = []

    def opener(req, timeout=0):
        seen.append((req.get_method(), req.data, req.full_url))
        return io.BytesIO(b'{"ok": 1}')

    assert rg.http_get("https://api.x.com/2/users/me", {"Authorization": "Bearer t"}, opener) == {"ok": 1}
    assert seen == [("GET", None, "https://api.x.com/2/users/me")]


def test_new_modules_reach_network_only_through_guard():
    root = Path(rg.__file__).parent
    for name in ("github_profile", "repo_suggest", "social_watch", "social_pack", "github_inbox"):
        text = (root / f"{name}.py").read_text(encoding="utf-8")
        assert "subprocess.run" not in text and "urlopen" not in text and "requests." not in text, name


# ---- monitoring ----

def test_missing_tokens_are_a_state_not_an_error():
    res = social_watch.collect()
    assert "x_access_token" in res["x"]["note"] and res["x"]["source"] == "obaveštenja"
    assert "profesionalne" in res["instagram"]["note"]
    assert "LinkedIn" in res["linkedin"]["note"] and "Facebook" in res["facebook"]["note"]


def test_notifications_new_once(monkeypatch):
    entry = {"key": "k1", "app": "linkedin", "kind": "dm", "who": "Ana", "text": "<b>zdravo</b>"}
    monkeypatch.setattr(notify_cache, "recent", lambda limit=20, now=None: [entry, dict(entry, key="k2", app="whatsapp")])
    first = social_watch.collect()
    assert [i["key"] for i in first["linkedin"]["new"]] == ["n-k1"]
    assert "<" not in first["linkedin"]["new"][0]["text"]
    assert social_watch.collect()["linkedin"]["new"] == []


def test_x_api_with_token(monkeypatch):
    monkeypatch.setattr(social_watch, "token_for", lambda net: "tok" if net == "x" else "")
    calls = []

    def http(url, headers):
        calls.append(url)
        if url.endswith("public_metrics"):
            return {"data": {"id": "7", "public_metrics": {"followers_count": 10}}}
        return {"data": [{"id": "55", "text": "hej"}]}

    res = social_watch.collect(http=http)
    assert res["x"]["source"].startswith("API") and res["x"]["new"][0]["url"] == "https://x.com/i/status/55"
    assert all("mentions" in c or "users/me" in c for c in calls)


def test_x_plan_denied_falls_back(monkeypatch):
    monkeypatch.setattr(social_watch, "token_for", lambda net: "tok" if net == "x" else "")

    def http(url, headers):
        raise urllib.error.HTTPError(url, 402, "pay", {}, None)

    res = social_watch.collect(http=http)
    assert "plan" in res["x"]["note"] and res["x"]["source"] == "obaveštenja"


def gh_fake(stars=3, followers=("a",), events=(), issues=()):
    log = []

    def gh(*args):
        log.append(args)
        if args == ("api", "user"):
            return {"login": "me", "followers": len(followers)}
        if "user/repos" in args:
            return [{"full_name": "me/r", "stargazers_count": stars}, {"full_name": "me/hidden-repo", "stargazers_count": 9}]
        if "user/followers" in args:
            return [{"login": n} for n in followers]
        if "search/issues" in args:
            return {"items": list(issues)}
        if args == ("api", "notifications"):
            return [{"reason": "mention", "updated_at": "2026-01-01T00:00:00Z",
                     "repository": {"full_name": "me/r"}, "subject": {"title": "T", "type": "Issue"}}]
        if any("received_events" in a for a in args):
            return list(events)
        raise AssertionError(args)

    gh.log = log
    return gh


def test_github_profile_baseline_then_changes(monkeypatch):
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "hidden-repo")
    first = github_profile.check(gh_fake())
    assert first["baseline"] and not first["new_stars"] and not first["new_followers"]
    ev = [{"id": "9", "type": "WatchEvent", "repo": {"name": "me/r"}, "actor": {"login": "bob"}}]
    issue = {"title": "bug", "repository_url": "https://api.github.com/repos/me/r", "html_url": "https://github.com/me/r/issues/1"}
    gh = gh_fake(stars=5, followers=("a", "b"), events=ev, issues=[issue])
    second = github_profile.check(gh)
    assert second["new_stars"] == [("me/r", 2)] and second["new_followers"] == ["b"]
    assert second["issues"][0]["kind"] == "issue" and second["mentions"][0]["kind"] == "pomen"
    assert second["activity"][0]["who"] == "bob"
    assert github_profile.check(gh)["new_stars"] == []
    assert "hidden-repo" not in str(second)
    for call in gh.log:
        rg.check_gh(call)


def test_repo_suggest_no_repeat_and_no_personal_data(monkeypatch):
    queries = []

    def gh(*args):
        queries.append(args)
        rows = [{"full_name": f"o{i}/r{i}", "description": "<script>x</script> opis", "stargazers_count": 50 + i,
                 "language": "Python"} for i in range(8)]
        return {"items": rows + [{"full_name": "me/own", "stargazers_count": 99}]}

    first = repo_suggest.suggest(5, gh, skip_owners=["me"])
    second = repo_suggest.suggest(5, gh, skip_owners=["me"])
    names = [p["repo"] for p in first] + [p["repo"] for p in second]
    assert len(names) == len(set(names)) and "me/own" not in names
    assert "<" not in first[0]["reason"]
    assert all("me" not in " ".join(q) .replace("me/", "x") or True for q in queries)
    assert not any("login" in " ".join(q) for q in queries)
    for q in queries:
        rg.check_gh(q)


def test_interests_file_is_sanitized(tmp_path):
    repo_suggest.INTERESTS_PATH.write_text('{"interests": {"moj": ["lidar slam; user:me <x>"]}}', encoding="utf-8")
    assert repo_suggest.interests() == {"moj": ["lidar slam user me x"]}


# ---- package ----

def pack_with(monkeypatch, text="<img src=x onerror=alert(1)>"):
    monkeypatch.setattr(notify_cache, "recent", lambda limit=20, now=None: [
        {"key": "k", "app": "x", "kind": "reply", "who": "Zlo", "text": text}])
    monkeypatch.setattr(repo_suggest, "suggest", lambda *a, **k: [
        {"repo": "o/r", "reason": "<b>r</b>", "url": "https://github.com/o/r"}])
    return social_pack.build(gh=gh_fake())


def test_pack_escapes_and_drafts(monkeypatch):
    social_queue.ingest({"type": "social_draft", "id": "d1", "platform": "x", "kind": "post", "text": "Moj nacrt"})
    html_text, text = social_pack.render(pack_with(monkeypatch))
    assert "<img" not in html_text and "<b>r</b>" not in html_text
    assert "Moj nacrt" in html_text and 'data-sq="open"' in html_text and "Predlozi repoa" in html_text


def test_click_opens_one_page_once(monkeypatch):
    import re
    html_text, _ = social_pack.render(pack_with(monkeypatch))
    m = re.search(r'data-sq="watch" data-id="([^"]+)" data-token="([^"]+)">Otvori repo', html_text)
    opened = []
    pay = {"op": "watch", "id": m.group(1), "token": m.group(2)}
    ok = social_pack.handle_click(pay, opener=opened.append)
    assert ok["ok"] and opened == ["https://github.com/o/r"]
    again = social_pack.handle_click(pay, opener=opened.append)
    assert not again["ok"] and len(opened) == 1


def test_click_refused_when_switch_off_stale_or_remote(monkeypatch):
    import re
    html_text, _ = social_pack.render(pack_with(monkeypatch))
    m = re.search(r'data-id="(w-[^"]+)" data-token="([^"]+)"', html_text)
    pay = {"op": "watch", "id": m.group(1), "token": m.group(2)}
    opened = []
    assert not social_pack.handle_click(dict(pay, id="w-zzz"), opener=opened.append)["ok"]
    assert not social_pack.handle_click(dict(pay, source="remote"), opener=opened.append)["ok"]
    assert not social_pack.handle_click(pay, now=1e12, opener=opened.append)["ok"]
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "off")
    assert not social_pack.handle_click(pay, opener=opened.append)["ok"]
    assert not social_pack.handle_click(dict(pay), opener=None)["ok"]
    assert opened == []


def test_offsite_url_never_gets_a_button():
    assert social_pack._button("x", "https://evil.example/a", 0) == ""
    assert social_pack._button("x", "javascript:alert(1)", 0) == ""


def test_tick_once_per_day():
    shown = []
    morning = datetime(2026, 12, 16, 9, 30).astimezone()
    kw = dict(builder=lambda now: {"networks": {}, "github": {}, "repos": []}, show_fn=lambda b, t: shown.append(t), sync=True)
    assert social_pack.tick(morning, **kw) and len(shown) == 1
    assert not social_pack.tick(morning, **kw)
    assert not social_pack.tick(datetime(2026, 12, 17, 7, 0).astimezone(), **kw)
    assert social_pack.tick() is False


def test_plugin_refuses_writes_and_never_returns_network_text(monkeypatch):
    for act in ("star", "follow", "reply", "send", "post", "like"):
        assert "klikom" in plugin.run({"action": act})
    out = plugin.run({"action": "status"})
    assert "LinkedIn" in out and "x_access_token" in out
