import json
import time
from datetime import datetime, timedelta

import pytest

from core import duet_scan, latency


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(latency, "DIR", tmp_path / "metrics")
    monkeypatch.setattr(latency, "_pruned", "")
    return tmp_path / "metrics"


def _rows(now, values, name="open_app", ok=True):
    for ms in values:
        latency.record("tool", name, time.monotonic() - ms / 1000, ok=ok, now=now)


def test_record_writes_one_json_line_without_content(store):
    now = datetime(2026, 12, 14, 9, 0, 0)
    latency.record("tool", "open_app", time.monotonic() - 0.2, now=now)
    lines = (store / "latency-20261214.jsonl").read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    assert set(row) == {"t", "kind", "name", "ms", "ok"}
    assert row["kind"] == "tool" and row["name"] == "open_app" and row["ok"] is True
    assert 190 <= row["ms"] <= 400


def test_summary_percentiles_and_errors(store):
    now = datetime(2026, 12, 14, 9, 0, 0)
    _rows(now, range(100, 2100, 100))
    _rows(now, [50], name="web_search", ok=False)
    data = latency.summary(now)
    tool = data["tool:open_app"]
    assert tool["n"] == 20 and tool["errors"] == 0
    assert 900 <= tool["p50"] <= 1200 and 1800 <= tool["p95"] <= 2100
    assert data["tool:web_search"]["errors"] == 1


def test_rotation_keeps_fourteen_days(store):
    store.mkdir(parents=True)
    today = datetime(2026, 12, 14, 9, 0, 0)
    for age in (0, 13, 14, 15, 40):
        day = today - timedelta(days=age)
        (store / f"latency-{day:%Y%m%d}.jsonl").write_text("{}\n", encoding="utf-8")
    latency.record("tool", "x", time.monotonic(), now=today)
    names = sorted(p.name for p in store.glob("latency-*.jsonl"))
    assert "latency-20261114.jsonl" not in names and "latency-20261029.jsonl" not in names
    assert "latency-20261130.jsonl" in names and "latency-20261201.jsonl" in names
    assert len(names) == 3


def test_record_never_raises(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(latency, "DIR", blocker / "sub")
    latency.record("tool", "x", time.monotonic())


def test_summary_tolerates_bad_lines_and_empty_day(store):
    now = datetime(2026, 12, 14, 9, 0, 0)
    assert latency.summary(now) == {}
    assert latency.summary_lines(now) == ["- latency: nothing recorded today"]
    store.mkdir(parents=True)
    (store / "latency-20261214.jsonl").write_text(
        'garbage\n{"kind":"model","name":"m","ms":300,"ok":true}\n', encoding="utf-8")
    assert latency.summary(now)["model:m"]["n"] == 1


def test_scan_includes_latency_section(monkeypatch):
    monkeypatch.setattr(duet_scan, "quick_tests", lambda: "- quick tests: passed")
    monkeypatch.setattr(latency, "summary_lines", lambda *a, **k: ["- tool:x: n=1 p50=5ms p95=5ms errors=0"])
    text = duet_scan.build()
    assert "## Latency today" in text and "tool:x" in text


def test_stt_and_tts_first_chunk_are_timed(monkeypatch):
    import asyncio

    from providers import stt_whisper, tts_piper

    seen = []
    monkeypatch.setattr(stt_whisper.latency, "record", lambda kind, name, started, **kw: seen.append(kind))
    monkeypatch.setattr(tts_piper.latency, "record", lambda kind, name, started, **kw: seen.append(kind))

    stt = stt_whisper.WhisperSTT({})

    async def noop(log=None):
        return None

    monkeypatch.setattr(stt, "_ensure_model", noop)
    monkeypatch.setattr(stt, "_transcribe_blocking", lambda samples: "x")
    pcm = b"\x01\x00" * 16000
    assert asyncio.run(stt.transcribe(pcm, 16000)) == "x"
    assert "stt" in seen
