import json
import types

import pytest

from core import export, optimizer


class Proc:
    def __init__(self, pid, name, cpu, mb):
        self.pid, self.name, self.cpu, self.rss, self.total = pid, name, cpu, mb * 1048576, 0.0


class FakePs:
    def __init__(self, procs, ram=50.0, battery=None):
        self.procs, self.ram, self.battery = procs, ram, battery

    def cpu_count(self):
        return 4

    def cpu_percent(self, _=None):
        return 55.0

    def virtual_memory(self):
        return types.SimpleNamespace(percent=self.ram)

    def sensors_battery(self):
        return self.battery


def sampler(ps):
    clock = {"t": 0.0}

    def tick():
        clock["t"] += 30.0
        return clock["t"]

    def snapshot():
        for p in ps.procs:
            p.total += p.cpu / 100.0 * 30.0
        return [(p.pid, p.name, p.total, p.rss) for p in ps.procs]

    return optimizer.Sampler(ps, snapshot=snapshot, clock=tick)


def _sampled(ps, n=optimizer.WINDOW + 1):
    s = sampler(ps)
    for _ in range(n):
        s.sample()
    return s


def test_hog_needs_the_whole_window_and_ignores_idle():
    procs = [Proc(1, "System Idle Process", 380, 0), Proc(2, "stuck.exe", 320, 300), Proc(3, "calm.exe", 8, 100)]
    s = sampler(FakePs(procs))
    for _ in range(3):
        s.sample()
    assert s.hogs() == []
    s = _sampled(FakePs(procs))
    hogs = s.hogs()
    assert [h[0] for h in hogs] == ["stuck.exe"] and hogs[0][1] == pytest.approx(80.0)
    found = optimizer.check_fast(s, 1000.0)
    assert found[0].id == "cpu:stuck.exe" and found[0].severity == 3


def test_memory_browser_ollama_battery():
    procs = [Proc(1, "chrome.exe", 1, 2500), Proc(2, "chrome.exe", 1, 1500), Proc(3, "ollama.exe", 1, 5000)]
    bat = types.SimpleNamespace(power_plugged=False, percent=18)
    s = _sampled(FakePs(procs, ram=93.0, battery=bat))
    ids = {f.id for f in optimizer.check_fast(s, 1.0)}
    assert {"ram:pressure", "ram:browser", "ram:ollama", "power:battery"} <= ids


def test_slow_checks_disk_and_downloads(tmp_path, monkeypatch):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    big = dl / "setup.exe"
    with big.open("wb") as f:
        f.truncate(3 * 1073741824)
    import os
    os.utime(big, (0, 0))
    ps = types.SimpleNamespace(disk_usage=lambda root: types.SimpleNamespace(free=5 * 1073741824, percent=96.0),
                               boot_time=lambda: 0.0)
    monkeypatch.setenv("TEMP", str(tmp_path / "none"))
    found = {f.id: f for f in optimizer.check_slow(30 * 86400 * 2, ps, tmp_path)}
    assert found["disk:low"].severity == 3 and "disk:downloads" in found and "boot:uptime" in found


def make(tmp_path, procs, **kw):
    clock = {"t": 10_000.0}
    said = []
    o = optimizer.Optimizer(sampler(FakePs(procs)), tmp_path / "opt.json", ready=lambda: True,
                            idle=lambda: 600.0, prompt=said.append, log=lambda m: None, clock=lambda: clock["t"], **kw)
    return o, clock, said


def test_speaks_once_then_respects_cooldown_dismiss_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(optimizer, "check_slow", lambda now: [])
    o, clock, said = make(tmp_path, [Proc(2, "stuck.exe", 320, 300)])
    for _ in range(optimizer.WINDOW + 1):
        o.scan(slow=False)
    assert o.maybe_speak() is not None and "stuck.exe" in said[0]
    assert o.maybe_speak() is None
    clock["t"] += optimizer.REPEAT_AFTER + 1
    assert o.maybe_speak() is not None and len(said) == 2
    assert o.dismiss("cpu:stuck.exe", 1)
    assert o.active() == []
    again = optimizer.Optimizer(store=tmp_path / "opt.json", clock=lambda: clock["t"])
    assert "cpu:stuck.exe" in again.dismissed and "cpu:stuck.exe" in again.findings


def test_quiet_when_not_ready_or_user_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(optimizer, "check_slow", lambda now: [])
    o, clock, said = make(tmp_path, [Proc(2, "stuck.exe", 320, 300)])
    for _ in range(optimizer.WINDOW + 1):
        o.scan(slow=False)
    o.idle = lambda: 5.0
    assert o.maybe_speak() is None
    o.idle, o.ready = (lambda: 600.0), (lambda: False)
    assert o.maybe_speak() is None
    o.ready, o.voice = (lambda: True), False
    assert o.maybe_speak() is None and said == []


def test_resolved_findings_disappear(tmp_path, monkeypatch):
    monkeypatch.setattr(optimizer, "check_slow", lambda now: [])
    procs = [Proc(2, "stuck.exe", 320, 300)]
    o, clock, _ = make(tmp_path, procs)
    for _ in range(optimizer.WINDOW + 1):
        o.scan(slow=False)
    assert o.active()
    procs[0].cpu = 0
    for _ in range(optimizer.WINDOW):
        o.scan(slow=False)
    assert o.active() == []


SAMPLE = """# Optimization report

Intro with **bold** text.

## Summary

| # | Area | Finding |
|---|---|---|
| 1 | cpu | stuck.exe |

## 1. Stuck process

1. Close it.
2. Restart it.

- a bullet
"""


@pytest.mark.parametrize("fmt", ["md", "txt", "html", "json", "docx", "xlsx"])
def test_export_formats(tmp_path, fmt):
    p = export.export("Optimization report", SAMPLE, fmt, tmp_path, data={"n": 1})
    assert p.suffix == "." + fmt and p.stat().st_size > 50
    if fmt == "html":
        t = p.read_text(encoding="utf-8")
        assert "<table>" in t and "<ol>" in t and "<b>bold</b>" in t
    if fmt == "json":
        assert json.loads(p.read_text(encoding="utf-8"))["data"] == {"n": 1}
    if fmt == "docx":
        from docx import Document
        assert any("Stuck process" in par.text for par in Document(str(p)).paragraphs)


def test_pdf_without_browser_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "_browsers", lambda: [])
    p = export.export("Optimization report", SAMPLE, "PDF", tmp_path)
    assert p.read_bytes()[:5] == b"%PDF-" and not list(tmp_path.glob("*.html"))


def test_unknown_format():
    with pytest.raises(ValueError):
        export.fmt_of("exe")
    assert export.fmt_of("Word") == "docx"


def test_report_markdown(tmp_path, monkeypatch):
    monkeypatch.setattr(optimizer, "check_slow", lambda now: [])
    o, _, _ = make(tmp_path, [Proc(2, "stuck.exe", 320, 300)])
    for _ in range(optimizer.WINDOW + 1):
        o.scan(slow=False)
    md = o.report_md("Fix the CPU first.")
    assert "| 1 | cpu | high |" in md and "## Analysis" in md and "System snapshot" in md
    assert export.blocks(md)[0] == {"h": "Optimization report", "level": 1}
