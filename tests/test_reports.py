import os
import time

from core import reports


def _roots(tmp_path, monkeypatch):
    briefs, results, repo = tmp_path / "b", tmp_path / "r", tmp_path / "p"
    for d in (briefs, results, repo):
        d.mkdir()
    monkeypatch.setattr(reports, "KINDS", {"brief": briefs, "result": results, "report": repo})
    monkeypatch.setattr(reports, "RESULTS", results)
    return briefs, results, repo


def test_find_latest_brief(tmp_path, monkeypatch):
    briefs, results, _ = _roots(tmp_path, monkeypatch)
    old = briefs / "2026-11-25.md"
    new = briefs / "2026-11-26.md"
    old.write_text("# Old\n\nx", encoding="utf-8")
    new.write_text("Today.\n\n## Mail\n- a", encoding="utf-8")
    os.utime(old, (time.time() - 99, time.time() - 99))
    (results / "other.md").write_text("# Something\n\nbody", encoding="utf-8")
    assert reports.find("morning brief")["name"] == "2026-11-26"
    assert reports.find("something")["kind"] == "result"
    assert reports.find("yesterday brief")["name"] == "2026-11-25"


def test_remember_skips_short_and_saves_long(tmp_path, monkeypatch):
    _, results, _ = _roots(tmp_path, monkeypatch)
    assert reports.remember("Tiny", "ok") is None
    path = reports.remember("Analysis of beam", "word " * 60)
    assert path and path.endswith(".md") and "analysis-of-beam" in path
    assert reports.catalog("result")[0]["title"] == "Analysis of beam"


def test_render_sections_tables_and_checklists():
    md = ("Intro line.\n\n## Plan\n- [x] done\n- [ ] todo\n1. first\n\n"
          "## Costs\n| Item | Cost |\n|---|---|\n| A | 10 |\n| B | 30 |\n")
    page = reports.render("T", md)
    assert "PLAN" in page and "COSTS" in page
    assert "✅" in page and "⬜" in page
    assert "<table" in page and page.count("height:8px") == 2


def test_render_escapes_html():
    page = reports.render("T", "## S\n<script>alert(1)</script> **bold**")
    assert "<script>" not in page and "<b>bold</b>" in page


def test_spoken_is_short_and_plain():
    md = "Lead **text** here.\n\n## One\n- x\n## Two\n- y"
    s = reports.spoken(md)
    assert "Lead text here." in s and "One, Two" in s and "*" not in s
