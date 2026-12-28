"""Asking for a report or brief must give today's, or say plainly why not.

Seen on the owner's machine on 2026-12-09: the morning brief failed to build
(the claude command was signed out, but the error shown was an unrelated
stderr notice), and "show the latest brief" then put the 2026-12-03 brief on
the screen as if it were today's.
"""
import os
import time
from types import SimpleNamespace

import pytest

from core import reports
from plugins import morning_brief
from plugins import reports as plugin

TODAY = "2026-12-09"


@pytest.fixture
def roots(tmp_path, monkeypatch):
    briefs, results, repo = tmp_path / "b", tmp_path / "r", tmp_path / "p"
    for d in (briefs, results, repo):
        d.mkdir()
    monkeypatch.setattr(reports, "KINDS", {"brief": briefs, "result": results, "report": repo})
    monkeypatch.setattr(reports, "RESULTS", results)
    monkeypatch.setattr(reports, "today", lambda: TODAY)
    drawn, started = [], []
    monkeypatch.setattr(plugin, "_draw", lambda item, text: drawn.append(item["name"]))
    monkeypatch.setattr(morning_brief, "start",
                        lambda lang, drafts, player: started.append(lang) or SimpleNamespace(id="j1"))
    return SimpleNamespace(briefs=briefs, results=results, repo=repo, drawn=drawn, started=started)


def _write(path, text, age=0):
    path.write_text(text, encoding="utf-8")
    if age:
        t = time.time() - age
        os.utime(path, (t, t))


def test_latest_brief_from_an_older_day_is_not_shown_and_today_is_prepared(roots):
    _write(roots.briefs / "2026-12-03.md", "Old day.\n---\n## Schedule\n- x", age=6 * 86400)
    for query in ("latest", "", "today", "morning brief", "today's brief"):
        roots.drawn.clear()
        roots.started.clear()
        out = plugin.run({"action": "show", "kind": "brief", "query": query, "language": "Serbian"})
        assert roots.drawn == [], query
        assert roots.started == ["Serbian"], query
        assert "no morning brief for today" in out and "older brief" in out


def test_todays_brief_is_shown_when_it_exists(roots):
    _write(roots.briefs / "2026-12-03.md", "Old day.", age=6 * 86400)
    _write(roots.briefs / f"{TODAY}.md", "Today.\n---\n## Schedule\n- y")
    out = plugin.run({"action": "read", "kind": "brief", "query": "latest"})
    assert roots.drawn == [TODAY] and roots.started == []
    assert f"from {TODAY}" in out and "older" not in out


def test_an_older_brief_named_by_the_user_is_shown_with_its_date(roots):
    _write(roots.briefs / "2026-12-08.md", "Yesterday.", age=86400)
    _write(roots.briefs / f"{TODAY}.md", "Today.")
    out = plugin.run({"action": "show", "query": "yesterday brief"})
    assert roots.drawn == ["2026-12-08"]
    assert "from 2026-12-08" in out and "older one" in out


def test_todays_report_that_does_not_exist_is_not_replaced_by_an_old_one(roots):
    _write(roots.repo / "2026-12-03-weekly-status-t1.md", "# Weekly status\n\nold", age=6 * 86400)
    out = plugin.run({"action": "show", "kind": "report", "query": "today"})
    assert roots.drawn == [] and roots.started == []
    assert "no report from today" in out and "NOT shown" in out and "2026-12-03" in out


def test_latest_result_says_its_date_when_it_is_older(roots):
    _write(roots.results / "2026-12-08-0811-background-task.md", "# Background task\n\nbody", age=86400)
    out = plugin.run({"action": "show", "kind": "result", "query": "latest"})
    assert roots.drawn == ["2026-12-08-0811-background-task"]
    assert "older one, not today's" in out


def test_day_comes_from_the_name_or_the_file_time():
    assert reports.day({"name": "2026-12-03-0357-morning-brief", "mtime": 0}) == "2026-12-03"
    t = time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
    assert reports.day({"name": "notes", "mtime": t}) == "2026-12-09"


def test_find_today_picks_the_dated_one_not_the_newest(roots):
    _write(roots.results / f"{TODAY}-0900-plan.md", "# Plan\n\ntoday", age=3600)
    _write(roots.results / "2026-12-08-2300-other.md", "# Other\n\nlater write")
    assert reports.find("today")["name"] == f"{TODAY}-0900-plan"


def test_brief_failure_reports_the_real_cause(tmp_path, monkeypatch):
    monkeypatch.setattr(morning_brief, "_claude", lambda: "claude")
    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    monkeypatch.setattr(morning_brief, "_prompt", lambda *a: "p")
    notice = ("Denying Bash also turns off the PowerShell tool, so Claude has neither. "
              "To use PowerShell, set CLAUDE_CODE_USE_POWERSHELL_TOOL=1.")
    done = SimpleNamespace(returncode=1, stdout="Failed to authenticate: OAuth session expired",
                           stderr=notice)
    monkeypatch.setattr(morning_brief.subprocess, "run", lambda *a, **k: done)
    with pytest.raises(RuntimeError) as e:
        morning_brief.build("English")
    msg = str(e.value)
    assert "signed out" in msg and "OAuth session expired" in msg and "PowerShell" not in msg
    assert not morning_brief.today_path().exists()


def test_brief_failure_without_output_says_so():
    assert "no answer" in morning_brief.failure(1, "", "")
    assert morning_brief.failure(2, "", "boom") == "boom"


def test_read_mark_without_todays_brief_does_not_count(tmp_path, monkeypatch):
    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    morning_brief.mark_read()
    assert not morning_brief.was_read()
    morning_brief.today_path().write_text("x", encoding="utf-8")
    assert morning_brief.was_read()


def test_only_one_brief_is_prepared_at_a_time(monkeypatch):
    from core import lifecycle

    busy = SimpleNamespace(title="Morning brief", id="j9")
    monkeypatch.setattr(lifecycle, "registry", lambda: SimpleNamespace(running=lambda: [busy]))
    monkeypatch.setattr(lifecycle, "spawn", lambda *a, **k: pytest.fail("second brief started"))
    assert morning_brief.start("English", True, None) is busy


def test_a_brief_that_cannot_start_is_reported(roots, monkeypatch):
    def broken(*a, **kwargs):
        raise RuntimeError("no worker")

    monkeypatch.setattr(morning_brief, "start", broken)
    out = plugin.run({"action": "read", "kind": "brief", "query": "today"})
    assert "could not be started: no worker" in out and roots.drawn == []
