import subprocess

import pytest

from core import repo_check as rc


def _git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = tmp_path / "work" / "Demo"
    folder.mkdir(parents=True)
    _git(folder, "init", "-b", "main")
    for key, value in (("user.name", "T"), ("user.email", "t@example.com"), ("core.autocrlf", "false")):
        _git(folder, "config", key, value)
    _git(folder, "remote", "add", "origin", "https://github.com/me/Demo.git")
    (folder / "app.py").write_bytes(b"def f(:\n    return 1\n")
    (folder / "ok.py").write_bytes(b"x = 1\n")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-m", "a")
    monkeypatch.setattr(rc, "WORKPLACE", tmp_path / "work")
    monkeypatch.setattr(rc, "HOME", tmp_path / "fixes")
    monkeypatch.setattr(rc, "ci_problems", lambda r: [])
    rc._fixes.clear()
    rc._tokens.clear()
    return folder


GOOD = '{"summary": "Ispravljena sintaksa.", "edits": [{"file": "app.py", "old": "def f(:", "new": "def f():"}]}'


def _branches(folder):
    return rc.git(folder, "branch", "--list", "vortis/*").strip()


def test_syntax_error_is_found_without_running_code(repo):
    assert [p["file"] for p in rc.syntax_errors(repo)] == ["app.py"]


def test_ci_reads_only_the_latest_run_of_each_workflow(monkeypatch):
    rows = [{"workflowName": "A", "status": "completed", "conclusion": "success"},
            {"workflowName": "A", "status": "completed", "conclusion": "failure"},
            {"workflowName": "B", "status": "completed", "conclusion": "failure", "url": "u", "databaseId": 4}]
    monkeypatch.setattr(rc.github_inbox, "_gh", lambda *a: rows)
    assert [p["run"] for p in rc.ci_problems({"name": "me/x", "branch": "main"})] == [4]


def test_unreachable_repo_is_reported_not_called_clean(monkeypatch):
    def down(_):
        raise RuntimeError("down")
    monkeypatch.setattr(rc, "repos", lambda: [{"name": "me/x", "branch": "main"}])
    monkeypatch.setattr(rc, "clones", dict)
    monkeypatch.setattr(rc, "ci_problems", down)
    assert "Nisam uspeo" in rc.spoken(rc.scan())


def test_fix_lands_on_own_branch_and_leaves_checkout_alone(repo):
    head = rc.git(repo, "rev-parse", "HEAD")
    done = rc.propose("demo", ask=lambda p: GOOD, tests=lambda f: None)
    assert done["ok"], done
    assert rc.git(repo, "rev-parse", "HEAD") == head and rc.git(repo, "status", "--porcelain") == ""
    assert b"def f(:" in (repo / "app.py").read_bytes()
    assert "def f():" in rc._fixes[done["id"]]["diff"] and _branches(repo)


@pytest.mark.parametrize("reply", [
    "", "nema", '{"edits": []}',
    '{"edits": [{"file": "../x.py", "old": "a", "new": "b"}]}',
    '{"edits": [{"file": "ok.py", "old": "x = 1", "new": "x = 2"}]}',
    '{"edits": [{"file": "app.py", "old": "def f(:", "new": "def f(("}]}'])
def test_bad_proposal_is_dropped_with_its_branch(repo, reply):
    assert not rc.propose("Demo", ask=lambda p: reply, tests=lambda f: None)["ok"]
    assert not _branches(repo) and not rc._fixes


def test_fix_that_breaks_tests_is_dropped(repo):
    runs = iter([{"ok": True, "failed": [], "output": ""}, {"ok": False, "failed": ["t"], "output": "t"}])
    assert not rc.propose("Demo", ask=lambda p: GOOD, tests=lambda f: next(runs))["ok"]
    assert not _branches(repo)


def _click(fid, **more):
    return {"op": "publish", "id": fid, "token": rc.issue_token(rc._fixes[fid]), **more}


def test_publish_needs_local_click_fresh_token_and_switch(repo, monkeypatch):
    sent = []
    fid = rc.propose("Demo", ask=lambda p: GOOD, tests=lambda f: None)["id"]

    def press(payload, **kw):
        return rc.handle_click(payload, publisher=lambda f: sent.append(f["branch"]) or "url", **kw)["ok"]
    monkeypatch.setattr(rc.send_guard, "switch_reason", lambda: "")
    assert not press(_click(fid, source="remote"))
    assert not press({"op": "publish", "id": fid, "token": "x"})
    assert not press(_click(fid), now=rc.time.time() + rc.TOKEN_TTL + 5)
    monkeypatch.setattr(rc.send_guard, "switch_reason", lambda: "off")
    assert not press(_click(fid))
    assert not sent
    monkeypatch.setattr(rc.send_guard, "switch_reason", lambda: "")
    assert press(_click(fid)) and len(sent) == 1


def test_discard_removes_branch(repo):
    fid = rc.propose("Demo", ask=lambda p: GOOD, tests=lambda f: None)["id"]
    assert rc.handle_click({"op": "discard", "id": fid})["ok"] and not _branches(repo)


def test_voice_cannot_publish():
    from plugins import repo_check
    assert "klik" in repo_check.run({"action": "publish"})
