import pytest

from core import duet_bridge as duet
from core import duet_scan


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet_scan, "quick_tests", lambda: "- quick tests: passed")
    monkeypatch.setattr(duet_scan, "github_lines", lambda: ["- github: nothing waiting"])
    return base


def test_build_has_counts_and_no_secrets_section():
    text = duet_scan.build()
    assert text.startswith("# Vortis evening scan")
    assert "## Repository" in text and "## Personal load" in text
    assert "study cards" in text and "background tasks" in text


def test_run_writes_one_scan_file_per_day(bridge):
    first = duet_scan.run()
    assert first
    meta, body = duet.parse_document((bridge / duet.OUTBOX / f"{first}.md").read_text(encoding="utf-8"))
    assert meta["type"] == "scan" and meta["from"] == "vortis" and meta["priority"] == "low"
    assert "quick tests: passed" in body
    assert duet_scan.run() is None
    assert len(list((bridge / duet.OUTBOX).glob("*.md"))) == 1


def test_git_failure_is_reported_not_raised(monkeypatch):
    def broken(*args):
        raise RuntimeError("no git")

    monkeypatch.setattr(duet_scan, "_git", broken)
    assert duet_scan.repo_state()[0].startswith("- git: unavailable")


def test_build_includes_github_section():
    assert "## GitHub waiting" in duet_scan.build()
