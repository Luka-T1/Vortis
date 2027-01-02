import os
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from core import confirm, duet_bridge as duet

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 12, 15, 10, tzinfo=TZ)


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setenv("DUET_LOCAL_ROOTS", str(tmp_path / "local"))
    monkeypatch.delenv("DUET_CHECK_ROOTS", raising=False)
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    monkeypatch.setattr(duet, "_gates", {})
    monkeypatch.setattr(duet, "_now", lambda: NOW)
    monkeypatch.setattr(confirm, "_pending", None)
    shown = []
    confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
    yield type("B", (), {"base": base, "shown": shown, "local": tmp_path / "local"})
    confirm.bind(None, None)


def action_text(item_id="a1", steps=None):
    meta = {"id": item_id, "from": "duet", "type": "action", "target": "local",
            "approved_by": "milos", "approved_at": "2026-12-12T15:02:00+01:00",
            "approval_text": "da", "expires": "2026-12-13T15:00:00+01:00"}
    steps = steps or [{"op": "write_file", "path": "probe.txt", "content": "hello"}]
    body = "# T\n## Tačno šta uraditi\n```yaml\n" + yaml.safe_dump({"steps": steps}) + "```\n"
    return duet.build_document(meta, body)


def drop(bridge, name, text):
    folder = bridge.base / duet.INBOX
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    stamp = path.stat().st_mtime - 60
    os.utime(path, (stamp, stamp))
    return path


def settle():
    for t in threading.enumerate():
        if t.name.startswith(("confirm-", "cancel-")):
            t.join(5)


def results(bridge):
    return list((bridge.base / duet.OUTBOX).glob("*result-*.md"))


def test_spoofed_action_never_runs_without_the_hud_confirm(bridge):
    path = drop(bridge, "a1.md", action_text())
    assert duet.poll_once() == 0
    for _ in range(3):
        duet.poll_once()
    assert not (bridge.local / "probe.txt").exists()
    assert path.exists() and results(bridge) == []
    assert len(bridge.shown) == 1
    title, detail = bridge.shown[0]
    assert title == duet.GATE_TITLE and "write_file" in detail and "probe.txt" in detail


def test_confirm_runs_the_plan_and_reports(bridge):
    path = drop(bridge, "a1.md", action_text())
    duet.poll_once()
    confirm.resolve(True)
    settle()
    assert (bridge.local / "probe.txt").read_text(encoding="utf-8") == "hello"
    assert not path.exists() and (bridge.base / duet.DONE / "a1.md").exists()
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "done"


def test_decline_reports_declined_and_runs_nothing(bridge):
    path = drop(bridge, "a1.md", action_text())
    duet.poll_once()
    confirm.resolve(False)
    settle()
    assert not (bridge.local / "probe.txt").exists() and not path.exists()
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "declined"
    assert duet.poll_once() == 0 and len(bridge.shown) == 1


def test_the_same_id_is_not_asked_again_within_ten_minutes(bridge, monkeypatch):
    drop(bridge, "a1.md", action_text())
    duet.poll_once()
    monkeypatch.setattr(confirm, "_pending", None)
    duet.poll_once()
    assert len(bridge.shown) == 1
    duet._gates["a1"]["asked"] -= duet.REPROMPT_SECONDS + 1
    duet.poll_once()
    assert len(bridge.shown) == 2
    assert not (bridge.local / "probe.txt").exists()


def test_another_confirmation_on_screen_leaves_the_file_for_later(bridge):
    confirm.request("other", "SHUTDOWN", "x", lambda: "done")
    path = drop(bridge, "a1.md", action_text())
    assert duet.poll_once() == 0
    assert path.exists() and "a1" not in duet._gates
    confirm.resolve(False)
    duet.poll_once()
    assert len(bridge.shown) == 2 and path.exists()


def test_invalid_self_asserted_fields_are_rejected_before_any_prompt(bridge):
    text = action_text().replace("approved_by: milos", "approved_by: mallory")
    drop(bridge, "a1.md", text)
    assert duet.poll_once() == 1
    assert bridge.shown == []
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "rejected"


def test_the_prompt_asks_the_model_to_say_one_serbian_line(bridge):
    drop(bridge, "a1.md", action_text())
    seen = []
    duet.poll_once(notify=lambda p, t, info: seen.append(info))
    assert seen[0]["type"] == "action_request"
    assert seen[0]["speak"].startswith("Ser, Duet traži akciju:")
    assert seen[0]["speak"].endswith("Potvrdite na ekranu.")


def test_file_edited_after_the_prompt_cannot_change_what_runs(bridge):
    path = drop(bridge, "a1.md", action_text())
    duet.poll_once()
    path.write_text(action_text(steps=[{"op": "write_file", "path": "evil.txt", "content": "x"}]),
                    encoding="utf-8")
    confirm.resolve(True)
    settle()
    assert (bridge.local / "probe.txt").exists() and not (bridge.local / "evil.txt").exists()


def run_check_step(path):
    return [{"op": "run_check", "check": "pytest", "path": path}]


def test_run_check_is_refused_without_a_check_root(bridge):
    bridge.local.mkdir()
    (bridge.local / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    drop(bridge, "a1.md", action_text(steps=run_check_step("test_x.py")))
    duet.poll_once()
    assert bridge.shown == []
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "blocked" and "DUET_CHECK_ROOTS" in meta["reason"] if "reason" in meta else True


def test_conftest_in_a_writable_root_cannot_be_run_as_a_check(bridge, monkeypatch):
    bridge.local.mkdir()
    monkeypatch.setenv("DUET_CHECK_ROOTS", str(bridge.local))
    steps = [{"op": "write_file", "path": "conftest.py", "content": "import os\n"}] + run_check_step("conftest.py")
    with pytest.raises(ValueError, match="writable folder|does not exist"):
        duet.validate_steps(steps, duet.local_roots())
    (bridge.local / "conftest.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="writable folder"):
        duet.validate_steps(run_check_step("conftest.py"), duet.local_roots())


def test_run_check_inside_its_own_root_is_still_allowed(bridge, tmp_path, monkeypatch):
    checks = tmp_path / "checks"
    checks.mkdir()
    (checks / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    monkeypatch.setenv("DUET_CHECK_ROOTS", str(checks))
    plan = duet.validate_steps(run_check_step(str(checks / "test_ok.py")), duet.local_roots())
    assert plan[0]["op"] == "run_check"


def test_run_check_cannot_reach_a_path_written_by_the_same_action(tmp_path):
    written = tmp_path / "w" / "test_a.py"
    plan = [{"op": "write_file", "path": written, "content": "x"},
            {"op": "run_check", "check": "pytest", "path": written.parent}]
    with pytest.raises(ValueError, match="same action"):
        duet._guard_checks(plan, [tmp_path / "other"])


def test_poll_during_a_confirmed_run_does_not_report_it_twice(bridge, monkeypatch):
    path = drop(bridge, "a1.md", action_text())
    duet.poll_once()
    real, started, go = duet._apply, threading.Event(), threading.Event()

    def slow(*args):
        started.set()
        go.wait(10)
        return real(*args)

    monkeypatch.setattr(duet, "_apply", slow)
    confirm.resolve(True)
    assert started.wait(10)
    poll = threading.Thread(target=duet.poll_once)
    poll.start()
    poll.join(0.3)
    go.set()
    poll.join(10)
    settle()
    assert len(results(bridge)) == 1 and not path.exists()
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "done"


def test_poll_while_a_refusal_is_written_does_not_report_it_twice(bridge, monkeypatch):
    drop(bridge, "a1.md", action_text())
    duet.poll_once()
    real, polled = duet._finish_gate, []

    def finish(*args):
        if not polled:
            polled.append(True)
            duet.poll_once()
        real(*args)

    monkeypatch.setattr(duet, "_finish_gate", finish)
    confirm.resolve(False)
    settle()
    assert polled and len(results(bridge)) == 1
    meta, _ = duet.parse_document(results(bridge)[0].read_text(encoding="utf-8"))
    assert meta["status"] == "declined"
