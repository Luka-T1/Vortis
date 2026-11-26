import pytest

from core import usage


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "LOG", tmp_path / "usage.jsonl")
    monkeypatch.setattr(usage, "_rows", [])
    usage.CONTEXT.clear()


def test_opus_counts_more_than_sonnet():
    u = {"input_tokens": 1000, "output_tokens": 500}
    assert usage.cost(u, "opus") == 5 * usage.cost(u, "sonnet")


def test_cache_reads_are_cheap():
    assert usage.cost({"cache_read_input_tokens": 10000}, "sonnet") == 1000


def test_record_and_summary():
    usage.record("operate", "claude-opus", {"input_tokens": 2000, "output_tokens": 1000}, 4)
    assert usage.today() == {"operate": 15000}
    assert "15,000" in usage.summary()


def test_estimate_uses_measured_average():
    assert usage.estimate("think", "sonnet") == usage.GUESS[("think", "sonnet")]
    for _ in range(3):
        usage.record("think", "sonnet", {"input_tokens": 4000})
    assert usage.estimate("think", "sonnet") == 4000
    assert usage.estimate("think", "sonnet", 3) == 12000


def test_stale_session_after_big_context():
    usage.record("think", "sonnet", {"cache_read_input_tokens": 30000}, 1, "think")
    assert usage.stale("think")
    assert not usage.stale("other")


def test_banal_questions():
    assert usage.banal("what is a bolt")
    assert not usage.banal("compare two beam sections")
    assert not usage.banal("moles in 3 g of water")
    assert not usage.banal("a very long question that has many many words in it")


@pytest.mark.parametrize("text,expected", [
    ("da", True), ("Nastavi.", True), ("yes", True), ("go ahead", True),
    ("ne", False), ("Otkaži", False), ("cancel", False),
    ("da li je to tačno", None), ("", None), ("jarvis startup", None),
])
def test_verdict(text, expected):
    assert usage.verdict(text) is expected


def test_gate_runs_small_jobs_directly():
    assert usage.gate("think", "sonnet", 1000, "q", lambda: "ran") == "ran"


def test_gate_asks_for_big_jobs(monkeypatch):
    from core import confirm

    shown = []
    monkeypatch.setattr(confirm, "_show_cb", lambda t, d: shown.append(t))
    out = usage.gate("operate", "opus", 120000, "big task", lambda: "ran")
    assert out.startswith("[CONFIRMATION_PENDING]") and "120,000" in out
    assert shown and "120k" in shown[0]
    assert confirm.pending_key() == "claude-tokens"
    confirm.resolve(False)
    assert confirm.pending_key() == ""
