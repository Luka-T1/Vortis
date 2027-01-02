import subprocess

import pytest

from core import duet_scan, github_inbox as gi

NOTES = [
    {"reason": "review_requested", "updated_at": "2026-12-14T08:00:00Z", "repository": {"full_name": "me/app", "name": "app"},
     "subject": {"title": "Fix login", "type": "PullRequest", "url": "https://api.github.com/repos/me/app/pulls/3"}},
    {"reason": "mention", "updated_at": "2026-12-14T09:00:00Z", "repository": {"full_name": "me/Hidden-Repo", "name": "Hidden-Repo"},
     "subject": {"title": "secret thing", "type": "Issue", "url": "https://api.github.com/repos/me/Hidden-Repo/issues/1"}},
    {"reason": "mention", "updated_at": "2026-12-14T07:00:00Z", "repository": {"full_name": "me/lib", "name": "lib"},
     "subject": {"title": "Question", "type": "Issue", "url": "u"}},
]
SEARCH = [
    {"repository": {"nameWithOwner": "org/hidden-repo"}, "title": "hidden", "number": 1, "url": "x", "updatedAt": "2026-12-14T10:00:00Z"},
    {"repository": {"nameWithOwner": "org/api"}, "title": "Add cache", "number": 2, "url": "y", "updatedAt": "2026-12-13T10:00:00Z"},
    {"repository": {"nameWithOwner": "me/app"}, "title": "Fix login", "number": 3, "url": "z", "updatedAt": "2026-12-14T08:00:00Z"},
]


@pytest.fixture
def fake(monkeypatch):
    def gh(*args):
        return NOTES if args[0] == "api" else SEARCH

    monkeypatch.setattr(gi, "_gh", gh)
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "other, hidden-repo")


def test_blocked_repo_filtered_everywhere(fake):
    found = gi.collect()
    blob = repr(found).lower() + gi.summary().lower() + "\n".join(gi.scan_lines()).lower()
    assert "hidden-repo" not in blob and "secret thing" not in blob and "hidden" not in blob


def test_sorted_newest_first_and_deduped(fake):
    found = gi.collect()
    assert [i["title"] for i in found] == ["Fix login", "Question", "Add cache"]
    assert found[0]["kind"] == "review"


def test_summary_counts_reviews(fake):
    assert "2 čeka tvoj review" in gi.summary()


def test_partial_failure_still_returns(monkeypatch):
    def gh(*args):
        if args[0] == "api":
            raise RuntimeError("401")
        return SEARCH

    monkeypatch.setattr(gi, "_gh", gh)
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "other, hidden-repo")
    assert [i["title"] for i in gi.collect()] == ["Fix login", "Add cache"]


def test_total_failure_reports_unavailable(monkeypatch):
    def gh(*args):
        raise RuntimeError("down")

    monkeypatch.setattr(gi, "_gh", gh)
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "other, hidden-repo")
    assert "nije dostupan" in gi.summary()
    assert gi.items() == []
    assert gi.scan_lines() == ["- github: unavailable"]


def test_gh_missing(monkeypatch):
    monkeypatch.setattr(gi.readonly_guard.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError):
        gi._gh("api", "notifications")


def test_scan_lines_list_items(fake):
    lines = gi.scan_lines()
    assert lines[0] == "- github items waiting: 3"
