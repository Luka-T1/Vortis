from datetime import datetime, timedelta, timezone

import pytest
import yaml

from core import duet_bridge as duet

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 12, 15, 10, tzinfo=TZ)


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setenv("DUET_LOCAL_ROOTS", str(tmp_path / "local"))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    return base


def front(path):
    return duet.parse_document(path.read_text(encoding="utf-8"))


def action_doc(item_id="20261212-1500_test", steps=None, **over):
    meta = {
        "id": item_id,
        "from": "duet",
        "type": "action",
        "target": "local",
        "approved_by": "milos",
        "approved_at": "2026-12-12T15:02:00+01:00",
        "approval_text": "da, uradi",
        "expires": "2026-12-13T15:00:00+01:00",
    }
    meta.update(over)
    meta = {k: v for k, v in meta.items() if v is not None}
    steps = steps if steps is not None else [{"op": "write_file", "path": "probe.txt", "content": "hello"}]
    body = ("# Test\n## Tačno šta uraditi\n```yaml\n" + yaml.safe_dump({"steps": steps}) + "```\n## Granice\nNista drugo.")
    return duet.build_document(meta, body)


def drop(base, name, text, age=60):
    folder = base / duet.INBOX
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    stamp = path.stat().st_mtime - age
    import os
    os.utime(path, (stamp, stamp))
    return path


def test_send_writes_front_matter_and_filename(bridge):
    item_id = duet.send_to_duet("request", "Check the README", "body text", priority="high", now=NOW)
    assert item_id == "20261212-1510_check-the-readme"
    path = bridge / duet.OUTBOX / f"{item_id}.md"
    meta, body = front(path)
    assert meta["id"] == item_id and meta["from"] == "vortis"
    assert meta["type"] == "request" and meta["priority"] == "high"
    assert duet.aware(meta["created"]) == NOW
    assert body == "body text"


def test_send_is_atomic_and_leaves_no_tmp(bridge, monkeypatch):
    seen = []
    real = duet.os.replace

    def spy(src, dst):
        seen.append((str(src), str(dst)))
        assert str(src).endswith(".tmp") and not str(dst).endswith(".tmp")
        return real(src, dst)

    monkeypatch.setattr(duet.os, "replace", spy)
    duet.send_to_duet("ping", "ping", "x", now=NOW)
    assert any(dst.endswith("_ping.md") for _, dst in seen)
    assert not list((bridge / duet.OUTBOX).glob("*.tmp"))


def test_failed_write_keeps_no_partial_file(bridge, monkeypatch):
    real = duet.os.replace

    def boom(src, dst):
        if duet.OUTBOX in str(dst):
            raise OSError("sync lock")
        return real(src, dst)

    monkeypatch.setattr(duet.os, "replace", boom)
    duet.send_to_duet("ping", "ping", "x", now=NOW)
    assert not list((bridge / duet.OUTBOX).glob("*"))
    assert duet._ledger()["pending"]


def test_poll_skips_tmp_and_fresh_files(bridge):
    drop(bridge, "20261212-1500_a.md.tmp", action_doc())
    drop(bridge, "20261212-1500_b.md", duet.build_document({"id": "b", "from": "duet", "type": "result"}, "# Done\nx"), age=2)
    assert duet.poll_once() == 0
    assert (bridge / duet.INBOX / "20261212-1500_a.md.tmp").exists()
    assert (bridge / duet.INBOX / "20261212-1500_b.md").exists()


def test_poll_processes_result_and_moves_to_done(bridge):
    sent = duet.send_to_duet("request", "Research", "find x", now=NOW)
    doc = duet.build_document({"id": "r1", "from": "duet", "type": "result", "reply_to": sent, "priority": "high"}, "# Found it\n- a")
    drop(bridge, "20261212-1600_r1.md", doc)
    shown = []
    assert duet.poll_once(notify=lambda p, t: shown.append((p, t))) == 1
    assert shown == [("high", "result: Found it")]
    assert (bridge / duet.DONE / "20261212-1600_r1.md").exists()
    assert not (bridge / duet.INBOX / "20261212-1600_r1.md").exists()
    assert duet._ledger()["sent"][sent]["status"] == "answered"


def test_poll_survives_broken_files(bridge):
    drop(bridge, "bad.md", "no front matter here")
    drop(bridge, "worse.md", "---\n: [unclosed\n---\nx")
    assert duet.poll_once() == 0
    assert (bridge / duet.INBOX / "bad.md").exists()


def test_unavailable_folder_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.setenv("DUET_DIR", str(tmp_path / "no-drive"))
    assert duet.poll_once() == 0
    item_id = duet.send_to_duet("request", "Later", "x", now=NOW)
    assert item_id in duet._ledger()["pending"]
    duet.log_event("note", "queued")
    monkeypatch.setenv("DUET_DIR", str(tmp_path / "back"))
    (tmp_path / "back").mkdir()
    duet.poll_once()
    assert (tmp_path / "back" / duet.OUTBOX / f"{item_id}.md").exists()
    assert not duet._ledger()["pending"]
    logs = list((tmp_path / "back" / duet.LOG_DIR).glob("*_dnevni.md"))
    assert len(logs) == 1 and "queued" in logs[0].read_text(encoding="utf-8")


def test_unset_dir_is_unavailable(monkeypatch):
    monkeypatch.delenv("DUET_DIR")
    assert duet.duet_dir() is None and not duet.available()
    assert duet.start() is None


def test_daily_log_appends_to_one_file(bridge):
    duet.log_event("a", "first", now=NOW)
    duet.log_event("b", "second", now=NOW + timedelta(hours=1))
    files = list((bridge / duet.LOG_DIR).glob("*"))
    assert [f.name for f in files] == ["20261212-2030_dnevni.md"]
    meta, body = front(files[0])
    assert meta["type"] == "log" and "first" in body and "second" in body


def test_ping_cli_writes_ping_file(bridge, capsys):
    assert duet.cli(["duet-ping"]) == 0
    files = list((bridge / duet.OUTBOX).glob("*_ping.md"))
    assert len(files) == 1 and front(files[0])[0]["type"] == "ping"
    assert duet.cli(["nonsense"]) == 2


def test_action_runs_once_and_reports(bridge, tmp_path):
    drop(bridge, "20261212-1500_test.md", action_doc())
    assert duet.check_action(front(bridge / duet.INBOX / "20261212-1500_test.md")[0], NOW, duet._ledger()) is None
    meta, body = front(bridge / duet.INBOX / "20261212-1500_test.md")
    out = duet.run_action(meta, body, now=NOW)
    assert out["status"] == "done"
    assert (tmp_path / "local" / "probe.txt").read_text(encoding="utf-8") == "hello"
    again = duet.run_action(meta, body, now=NOW)
    assert again["status"] == "rejected" and "already" in again["reason"]


def test_action_end_to_end_through_poll(bridge, tmp_path, monkeypatch):
    from core import confirm

    shown = []
    monkeypatch.setattr(confirm, "_pending", None)
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    monkeypatch.setattr(duet, "_now", lambda: NOW)
    drop(bridge, "20261212-1500_test.md", action_doc())
    assert duet.poll_once() == 0
    assert not (tmp_path / "local" / "probe.txt").exists()
    confirm.resolve(True)
    for t in __import__("threading").enumerate():
        if t.name.startswith("confirm-"):
            t.join(5)
    confirm.bind(None, None)
    assert (tmp_path / "local" / "probe.txt").exists()
    result = next((bridge / duet.OUTBOX).glob("*result-*.md"))
    meta, _ = front(result)
    assert meta["type"] == "action_result" and meta["status"] == "done"
    assert meta["reply_to"] == "20261212-1500_test"


@pytest.mark.parametrize("over,needle", [
    ({"approved_by": None}, "no approval"),
    ({"approved_by": "someone"}, "no approval"),
    ({"approval_text": None}, "approval text"),
    ({"approved_at": None}, "approval time"),
    ({"expires": "2026-12-12T15:00:00+01:00"}, "expired"),
    ({"expires": None}, "expiry"),
    ({"from": "milos"}, "not duet"),
    ({"target": "github"}, "target"),
    ({"approved_at": "2026-12-12T18:00:00+01:00"}, "future"),
])
def test_action_refused(bridge, tmp_path, over, needle):
    path = drop(bridge, "a.md", action_doc(**over))
    meta, body = front(path)
    out = duet.run_action(meta, body, now=NOW)
    assert out["status"] == "rejected" and needle in out["reason"]
    assert not (tmp_path / "local").exists()


@pytest.mark.parametrize("step", [
    {"op": "delete", "path": "x"},
    {"op": "write_file", "path": "../escape.txt", "content": "x"},
    {"op": "write_file", "path": "C:/Windows/evil.txt", "content": "x"},
    {"op": "write_file", "path": ".env", "content": "x"},
    {"op": "write_file", "path": "p.txt", "content": "x", "mode": "0777"},
    {"op": "write_file", "path": "p.txt", "content": 5},
    {"op": "replace_text", "path": "missing.txt", "old": "a", "new": "b"},
])
def test_action_blocks_unsafe_steps(bridge, tmp_path, step):
    meta, body = front(drop(bridge, "a.md", action_doc(steps=[{"op": "write_file", "path": "ok.txt", "content": "fine"}, step])))
    out = duet.run_action(meta, body, now=NOW)
    assert out["status"] == "blocked"
    assert not (tmp_path / "local" / "ok.txt").exists()


def test_action_without_steps_is_blocked(bridge):
    doc = duet.build_document({"id": "n", "from": "duet", "type": "action", "target": "local", "approved_by": "milos",
                               "approved_at": "2026-12-12T15:02:00+01:00", "approval_text": "da",
                               "expires": "2026-12-13T15:00:00+01:00"}, "# Vague\nplease improve things")
    meta, body = duet.parse_document(doc)
    assert duet.run_action(meta, body, now=NOW)["status"] == "blocked"


def test_replace_text_needs_exact_single_match(bridge, tmp_path):
    root = tmp_path / "local"
    root.mkdir()
    (root / "cfg.txt").write_text("a=1\nb=2\n", encoding="utf-8")
    good = [{"op": "replace_text", "path": "cfg.txt", "old": "b=2", "new": "b=3"}]
    meta, body = duet.parse_document(action_doc("g", steps=good))
    assert duet.run_action(meta, body, now=NOW)["status"] == "done"
    assert (root / "cfg.txt").read_text(encoding="utf-8") == "a=1\nb=3\n"
    bad = [{"op": "replace_text", "path": "cfg.txt", "old": "zzz", "new": "q"}]
    meta, body = duet.parse_document(action_doc("h", steps=bad))
    assert duet.run_action(meta, body, now=NOW)["status"] == "blocked"


def test_notify_receives_result_info_when_it_accepts_three_arguments(bridge):
    inbox = bridge / "duet-output"
    inbox.mkdir()
    doc = duet.build_document(
        {"id": "r1", "from": "duet", "type": "result", "priority": "high", "speak": "Gotovo je."},
        "# Naslov\n\nTelo")
    (inbox / "r1.md").write_text(doc, encoding="utf-8")
    old = __import__("time").time() - 100
    got = []
    assert duet.poll_once(notify=lambda p, t, i: got.append((p, t, i)), now=old + 200) == 1
    priority, text, info = got[0]
    assert priority == "high" and info["title"] == "Naslov" and info["speak"] == "Gotovo je."
    assert info["body"].endswith("Telo") and info["type"] == "result"


def run_steps(bridge, steps, item_id="20261212-1500_ops"):
    meta, body = front(drop(bridge, f"{item_id}.md", action_doc(item_id=item_id, steps=steps)))
    return duet.run_action(meta, body, now=NOW)


@pytest.fixture
def sinks(monkeypatch):
    seen = {"card": [], "notify": []}
    monkeypatch.setitem(duet._sinks, "card", lambda t, b: seen["card"].append((t, b)))
    monkeypatch.setitem(duet._sinks, "notify", lambda t, p: seen["notify"].append((t, p)))
    return seen


def test_show_card_and_notify_reach_their_sinks(bridge, sinks):
    out = run_steps(bridge, [{"op": "show_card", "title": "Plan", "body": "- a"},
                             {"op": "notify", "text": "Gotovo", "priority": "high"}])
    assert out["status"] == "done"
    assert sinks["card"] == [("Plan", "- a")] and sinks["notify"] == [("Gotovo", "high")]


def test_effects_without_sinks_are_skipped_not_failed(bridge, monkeypatch):
    monkeypatch.setitem(duet._sinks, "card", None)
    out = run_steps(bridge, [{"op": "show_card", "title": "Plan", "body": "x"}])
    assert out["status"] == "done" and "skipped" in out["proof"][0]


def test_srs_add_uses_the_srs_module(bridge, monkeypatch):
    from core import srs

    added = []
    monkeypatch.setattr(srs, "add", lambda f, b, d="general": added.append((f, b, d)) or {"id": "c1", "deck": d})
    out = run_steps(bridge, [{"op": "srs_add", "front": "Q", "back": "A"},
                             {"op": "srs_add", "front": "Q2", "back": "A2", "deck": "os"}])
    assert out["status"] == "done"
    assert added == [("Q", "A", "general"), ("Q2", "A2", "os")]


def test_run_check_runs_whitelisted_pytest_inside_roots(bridge, tmp_path, monkeypatch):
    local = tmp_path / "checks"
    local.mkdir()
    monkeypatch.setenv("DUET_CHECK_ROOTS", str(local))
    (local / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    out = run_steps(bridge, [{"op": "run_check", "check": "pytest", "path": "test_ok.py"}])
    assert out["status"] == "done" and "pytest passed" in out["proof"][0]
    (local / "test_bad.py").write_text("def test_bad():\n    assert False\n", encoding="utf-8")
    out = run_steps(bridge, [{"op": "run_check", "check": "pytest", "path": "test_bad.py"}], "20261212-1501_bad")
    assert out["status"] == "done" and "pytest failed" in out["proof"][0]


@pytest.mark.parametrize("step", [
    {"op": "show_card", "title": "", "body": "x"},
    {"op": "show_card", "title": "t"},
    {"op": "show_card", "title": "t", "body": "x", "html": "<b>"},
    {"op": "show_card", "title": "t", "body": 5},
    {"op": "notify", "text": "x", "priority": "urgent"},
    {"op": "notify", "text": "x" * 501},
    {"op": "notify", "text": "x", "extra": 1},
    {"op": "srs_add", "front": "Q"},
    {"op": "srs_add", "front": "Q", "back": "A", "deck": "d" * 41},
    {"op": "srs_add", "front": "Q", "back": "A", "path": "x"},
    {"op": "run_check", "check": "pytest", "path": "../outside"},
    {"op": "run_check", "check": "pytest", "path": "missing_dir"},
    {"op": "run_check", "check": "rm -rf /", "path": "."},
    {"op": "run_check", "check": "pytest", "path": ".", "command": "whoami"},
    {"op": "run_check", "check": "pytest", "path": "C:/Windows"},
    {"op": "run_check", "path": "."},
])
def test_new_ops_refuse_bad_steps_and_run_nothing(bridge, tmp_path, sinks, step):
    out = run_steps(bridge, [{"op": "notify", "text": "first"}, step])
    assert out["status"] == "blocked"
    assert sinks["notify"] == [] and sinks["card"] == []
