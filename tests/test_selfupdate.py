import subprocess

import pytest

from core import selfupdate


def run(*args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                   env={**__import__("os").environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def commit(path, name, text, cwd):
    (path / name).write_text(text, encoding="utf-8")
    run("add", name, cwd=cwd)
    run("commit", "-q", "-m", f"add {name}", cwd=cwd)


@pytest.fixture
def repos(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    other = tmp_path / "other"
    run("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    run("clone", "-q", str(remote), str(work), cwd=tmp_path)
    run("checkout", "-q", "-b", "main", cwd=work)
    commit(work, "a.txt", "1", work)
    run("push", "-q", "-u", "origin", "main", cwd=work)
    run("clone", "-q", str(remote), str(other), cwd=tmp_path)
    return work, other


def test_describe_up_to_date_and_lists():
    assert selfupdate.describe({"behind": 0}) == "Everything is up to date."
    info = {"behind": 7, "branch": "main", "subjects": [f"s{i}" for i in range(7)]}
    assert selfupdate.describe(info) == "7 update(s) on main: s0; s1; s2; s3; s4 and 2 more."


def test_needs_packages():
    assert selfupdate.needs_packages(["core/x.py", "requirements.txt"])
    assert not selfupdate.needs_packages(["core/x.py", "docs/requirements.md"])


def test_check_reads_temporary_repo_with_local_remote(repos):
    work, other = repos
    info = selfupdate.check(work)
    assert info["branch"] == "main" and info["behind"] == 0 and info["ahead"] == 0 and info["remote"] is True
    commit(other, "b.txt", "2", other)
    run("push", "-q", "origin", "main", cwd=other)
    info = selfupdate.check(work)
    assert info["behind"] == 1 and info["subjects"] == ["add b.txt"] and info["files"] == ["b.txt"]
    commit(work, "c.txt", "3", work)
    assert selfupdate.check(work)["ahead"] == 1


def test_local_only_branch_gets_a_clear_message(repos):
    work, _ = repos
    run("checkout", "-q", "-b", "work/local-only", cwd=work)
    info = selfupdate.check(work)
    assert info["behind"] == 0 and info["remote"] is False
    text = selfupdate.describe(info)
    assert "work/local-only" in text and "no counterpart on origin" in text


def test_repository_without_origin(tmp_path):
    run("init", "-q", "-b", "main", cwd=tmp_path)
    commit(tmp_path, "a.txt", "1", tmp_path)
    assert "no remote named origin" in selfupdate.describe(selfupdate.check(tmp_path))


def test_unreachable_origin_raises_clear_error(repos, tmp_path):
    work, _ = repos
    run("remote", "set-url", "origin", str(tmp_path / "gone.git"), cwd=work)
    with pytest.raises(RuntimeError, match="cannot reach origin"):
        selfupdate.check(work)


def test_updates_come_from_the_private_remote_when_origin_is_another_repo(repos, tmp_path):
    work, other = repos[0], repos[1]
    stale = tmp_path / "stale.git"
    run("init", "-q", "--bare", "-b", "main", str(stale), cwd=tmp_path)
    run("remote", "rename", "origin", "private", cwd=work)
    run("remote", "add", "origin", str(stale), cwd=work)
    run("config", "--unset", "branch.main.remote", cwd=work)
    commit(other, "b.txt", "2", other)
    run("push", "-q", "origin", "main", cwd=other)
    info = selfupdate.check(work)
    assert info["source"] == "private" and info["behind"] == 1


def test_a_local_branch_says_how_far_it_is_behind_main(repos):
    work, other = repos[0], repos[1]
    commit(other, "b.txt", "2", other)
    run("push", "-q", "origin", "main", cwd=other)
    run("checkout", "-q", "-b", "work/local-only", cwd=work)
    text = selfupdate.describe(selfupdate.check(work))
    assert "1 commit(s) behind origin/main" in text
