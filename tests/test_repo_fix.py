import webbrowser

import pytest

from core import repo_fix, send_guard, social_pack, social_state
from plugins import social_watch as plugin

PATCH = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x = 1/0\n+x = 1\n"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(repo_fix, "STATE", tmp_path / "fixes.json")
    monkeypatch.setattr(repo_fix, "_actions", {})
    monkeypatch.setattr(repo_fix, "_account", {"login": "someuser", "id": "1"})
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "hidden-repo")
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "")
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: pytest.fail("real browser reached"))


def fake_gh(*args):
    path = args[1]
    if path.startswith("user/repos"):
        return [{"full_name": "someuser/tool", "default_branch": "main"},
                {"full_name": "someuser/hidden-repo", "default_branch": "main"},
                {"full_name": "other/thing", "default_branch": "main"},
                {"full_name": "someuser/forked", "default_branch": "main", "fork": True}]
    assert "hidden-repo" not in path and "other/" not in path and "forked" not in path
    if "/actions/runs" in path:
        return {"workflow_runs": [{"id": 7, "name": "tests", "conclusion": "failure", "html_url": "https://github.com/someuser/tool/actions/runs/7"}]}
    if "/issues" in path:
        return [{"number": 3, "title": "crash on start", "html_url": "https://github.com/someuser/tool/issues/3"},
                {"number": 4, "title": "a PR", "pull_request": {}, "html_url": "x"}]
    raise AssertionError(path)


class Git:
    def __init__(self, head="abc123", fail=None):
        self.calls, self.head, self.fail = [], head, fail

    def __call__(self, cmd, cwd=None, **kw):
        self.calls.append((cmd, cwd))
        name = next((c for c in cmd[1:] if not c.startswith("-") and "=" not in c), "")
        if self.fail == name:
            return type("D", (), {"returncode": 1, "stdout": "", "stderr": "boom"})()
        out = self.head if "rev-parse" in cmd else ("https://github.com/someuser/tool/pull/9" if cmd[1:3] == ["pr", "create"] else "")
        return type("D", (), {"returncode": 0, "stdout": out, "stderr": ""})()


def prepared(tmp_path, git=None):
    repo_fix.scan(fake_gh)
    item = repo_fix.items()[0]
    git = git or Git()
    (tmp_path / "w" / "tool" / ".git").mkdir(parents=True)
    res = repo_fix.prepare(item["id"], PATCH, "Fix the crash", runner=git, root=tmp_path / "w")
    return item, res, git


def test_scan_reads_only_own_repos_and_dedups():
    fresh = repo_fix.scan(fake_gh)
    assert {i["kind"] for i in fresh} == {"ci", "issue"} and all(i["repo"] == "someuser/tool" for i in fresh)
    assert repo_fix.scan(fake_gh) == []
    assert len(repo_fix.items()) == 2


@pytest.mark.parametrize("repo,ok", [("someuser/tool", True), ("someuser/hidden-repo", False), ("someuser/HIDDEN-REPO", False),
                                     ("someuser/Vortis", True), ("someone/tool", False), ("someuser/../x", False), ("tool", False)])
def test_eligible(repo, ok):
    assert (repo_fix.eligible(repo) == "") is ok


@pytest.mark.parametrize("patch", ["", "just words", "diff --git a/../x b/../x\n--- a/../x\n+++ b/../x\n",
                                   "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n",
                                   "--- a/.env\n+++ b/.env\n", "--- /dev/null\n+++ b//etc/passwd\n",
                                   "GIT binary patch\n", PATCH + "x" * 70000])
def test_bad_patches_refused(patch):
    with pytest.raises(repo_fix.FixRefused):
        repo_fix.check_patch(patch)


def test_prepare_makes_separate_branch_and_pushes_nothing(tmp_path):
    item, res, git = prepared(tmp_path)
    assert res["ok"] and res["branch"] == "vortis/fix-" + item["id"]
    subcommands = [next(c for c in cmd[1:] if c in repo_fix.GIT_ALLOWED) for cmd, _ in git.calls]
    assert "push" not in subcommands and "checkout" in subcommands and "commit" in subcommands
    commit = next(cmd for cmd, _ in git.calls if "commit" in cmd)
    assert "Co-Authored" not in " ".join(commit) and "user.name=someuser" in commit
    assert repo_fix.find(item["id"])["status"] == "prepared"


def test_prepare_refuses_blocked_repo(tmp_path):
    state = {"items": {"aa": {"id": "aa", "kind": "issue", "repo": "someuser/hidden-repo", "title": "t", "url": "u",
                              "base": "main", "status": "found", "ref": "1"}}}
    social_state.save(repo_fix.STATE, state)
    git = Git()
    assert not repo_fix.prepare("aa", PATCH, runner=git, root=tmp_path)["ok"] and git.calls == []


def test_publish_needs_a_click_token_and_pushes_only_the_vortis_branch(tmp_path):
    item, _, git = prepared(tmp_path)
    token = repo_fix.issue_token(repo_fix.find(item["id"]))
    res = repo_fix.handle_click({"op": "fix", "id": item["id"], "token": token}, runner=git)
    assert res["ok"] and res["url"].endswith("/pull/9")
    pushes = [cmd for cmd, _ in git.calls if "push" in cmd]
    assert len(pushes) == 1 and pushes[0][-1] == f"refs/heads/vortis/fix-{item['id']}" and "--force" not in pushes[0]
    pr = next(cmd for cmd, _ in git.calls if cmd[1:3] == ["pr", "create"])
    assert "--draft" in pr and "merge" not in pr
    assert repo_fix.find(item["id"])["status"] == "published"
    again = repo_fix.handle_click({"op": "fix", "id": item["id"], "token": token}, runner=git)
    assert not again["ok"]


def test_publish_refused_without_token_or_when_kill_switch_is_off(tmp_path, monkeypatch):
    item, _, git = prepared(tmp_path)
    before = len(git.calls)
    assert not repo_fix.handle_click({"op": "fix", "id": item["id"], "token": "nope"}, runner=git)["ok"]
    token = repo_fix.issue_token(repo_fix.find(item["id"]))
    monkeypatch.setattr(send_guard, "switch_reason", lambda: "off")
    assert not repo_fix.handle_click({"op": "fix", "id": item["id"], "token": token}, runner=git)["ok"]
    assert not repo_fix.handle_click({"op": "fix", "id": item["id"], "token": token, "source": "voice"}, runner=git)["ok"]
    assert len(git.calls) == before


def test_publish_refused_when_branch_moved_after_it_was_shown(tmp_path):
    item, _, git = prepared(tmp_path)
    token = repo_fix.issue_token(repo_fix.find(item["id"]))
    git.head = "other"
    res = repo_fix.handle_click({"op": "fix", "id": item["id"], "token": token}, runner=git)
    assert not res["ok"] and not any("push" in cmd for cmd, _ in git.calls)


def test_git_guard_allows_no_arbitrary_push(tmp_path):
    for args in (["push", "-f", "origin", "main"], ["push", "-u", "origin", "refs/heads/main"],
                 ["push", "--force", "origin", "refs/heads/vortis/fix-abcdef12"], ["config", "x"], ["merge", "main"]):
        with pytest.raises(repo_fix.FixRefused):
            repo_fix._git(args, tmp_path, Git())


def test_render_shows_button_only_for_prepared(tmp_path):
    repo_fix.scan(fake_gh)
    assert "data-sq=\"fix\"" not in repo_fix.render()
    prepared(tmp_path)
    assert "data-sq=\"fix\"" in repo_fix.render() and "Pošalji nacrt PR-a" in repo_fix.render()


def test_plugin_cannot_push_or_merge():
    for action in ("push", "pr", "merge", "publish"):
        assert plugin.run({"action": action}) == plugin.REFUSED


def test_pack_build_includes_bug_findings(monkeypatch):
    monkeypatch.setattr(social_pack.github_profile, "check", lambda gh=None, commit=True: {"error": "x"})
    monkeypatch.setattr(social_pack.repo_suggest, "suggest", lambda *a, **k: [])
    monkeypatch.setattr(social_pack.social_watch, "collect", lambda *a, **k: {})
    social_pack.build(gh=fake_gh)
    assert len(repo_fix.items()) == 2
