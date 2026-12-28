import time

import pytest

from core import lifecycle
from core.delivery import Outbox
from core.lifecycle import CANCELLED, DELIVERED, EXECUTING, FAILED, Registry
from tests.test_lifecycle import FakePlayer, Voice, wait_for


@pytest.fixture
def env(monkeypatch):
    reg = Registry()
    voice = Voice()
    box = Outbox(registry_fn=lambda: reg, sink=voice.say, tick=0.01, retry=(0.02,))
    lifecycle.reset(reg, box, FakePlayer())
    monkeypatch.setattr("core.reports.remember", lambda *a, **k: None)
    yield reg, box, voice
    box.stop()
    lifecycle.reset()


def test_morning_brief_tool_acknowledges_then_delivers(env, monkeypatch):
    from plugins import morning_brief

    reg, box, voice = env
    monkeypatch.setattr(morning_brief, "build",
                        lambda lang, drafts: "Standup at nine, two mails need you.\n---\n## Schedule\n- 09:00 standup")
    player = FakePlayer()
    reg.user_turn("prepare my morning briefing")
    tool_job = reg.new("morning_brief")
    reg.start(tool_job)
    answer = lifecycle.within(tool_job, morning_brief.run, {"language": "Serbian"}, player)
    assert answer.startswith(f"Started as task {tool_job.id}")
    assert tool_job.detached
    assert wait_for(lambda: tool_job.status == DELIVERED)
    assert player.shown == [("Morning brief", "Standup at nine, two mails need you.\n\n## Schedule\n- 09:00 standup")]
    assert len(voice.said) == 1 and "on the user's screen" in voice.said[0]
    assert "Standup at nine" not in voice.said[0]          # shown, not read aloud


def test_morning_brief_failure_is_spoken(env, monkeypatch):
    from plugins import morning_brief

    reg, box, voice = env

    def broken(lang, drafts):
        raise RuntimeError("calendar unreachable")

    monkeypatch.setattr(morning_brief, "build", broken)
    job = morning_brief.start("Serbian", True, FakePlayer())
    assert wait_for(lambda: job.failure_reported)
    assert job.status == FAILED
    assert len(voice.said) == 1 and "could not be prepared" in voice.said[0]


def test_routine_brief_without_a_tool_call_is_its_own_job(env, monkeypatch):
    from plugins import morning_brief

    reg, box, voice = env
    monkeypatch.setattr(morning_brief, "build", lambda lang, drafts: "Quiet day.\n---\n## Schedule\n- none")
    job = morning_brief.start("Serbian", True, FakePlayer())
    assert job.origin == "background"
    assert wait_for(lambda: job.status == DELIVERED)


@pytest.fixture
def engine(env, tmp_path, monkeypatch):
    from core.tasks import desktop
    from core.tasks.engine import TaskEngine

    reg, box, voice = env
    player = FakePlayer()
    replies = iter([{"text": "The answer is 7.", "calls": []}])
    eng = TaskEngine(tmp_path / "tasks", tmp_path / "reports", [tmp_path / "agents"],
                     notify=desktop._notify, ask_fn=lambda *a: next(replies), tick=0.02,
                     context_fn=lambda: {"assistant_name": "JARVIS", "user_name": "", "language": ""})
    monkeypatch.setattr(desktop, "_engine", eng)
    monkeypatch.setattr(desktop, "_player", player)
    reg.listen(desktop._on_job)
    yield eng, player
    eng.shutdown()


def test_engine_task_result_is_delivered_and_recorded(env, engine):
    from core.tasks import desktop

    reg, box, voice = env
    eng, player = engine
    reg.user_turn("research seven")
    owner = reg.new("background_tasks")
    t = eng.start("work out seven")
    lifecycle.within(owner, desktop.track, t)
    job = reg.get(t["id"])
    assert wait_for(lambda: job.status == DELIVERED, 5)
    assert player.shown and "The answer is 7." in player.shown[0][1]
    assert len(voice.said) == 1 and "The answer is 7." in voice.said[0]
    assert wait_for(lambda: eng.get(t["id"]).get("delivered"))


def test_engine_result_is_shown_also_after_the_user_moved_on(env, engine):
    from core.tasks import desktop

    reg, box, voice = env
    eng, player = engine
    reg.user_turn("research seven")
    owner = reg.new("background_tasks")
    t = eng.start("work out seven", not_before=time.time() + 0.3)
    lifecycle.within(owner, desktop.track, t)
    reg.user_turn("open the calculator")
    job = reg.get(t["id"])
    assert wait_for(lambda: job.status == DELIVERED, 5)
    assert len(player.shown) == 1 and "The answer is 7" in player.shown[0][1]
    assert "moved on" in voice.said[0]


def test_undelivered_engine_result_is_delivered_after_a_restart(env, engine):
    from core.tasks import desktop

    reg, box, voice = env
    eng, player = engine
    voice.up = False
    t = eng.start("work out seven")
    assert wait_for(lambda: eng.get(t["id"])["status"] == "done", 5)
    time.sleep(0.1)
    assert not eng.get(t["id"]).get("delivered")
    box.stop()
    fresh_reg = Registry()
    fresh_voice = Voice()
    fresh_box = Outbox(registry_fn=lambda: fresh_reg, sink=fresh_voice.say, tick=0.01, retry=(0.02,))
    lifecycle.reset(fresh_reg, fresh_box, player)
    fresh_reg.listen(desktop._on_job)
    desktop._redeliver(eng)
    job = fresh_reg.get(t["id"])
    assert wait_for(lambda: job.status == DELIVERED)
    assert len(fresh_voice.said) == 1
    assert wait_for(lambda: eng.get(t["id"]).get("delivered"))
    fresh_box.stop()


def test_task_control_cancel_and_show(env):
    from plugins import task_control

    reg, box, voice = env
    player = FakePlayer()
    gate = {"go": False}

    def slow(p):
        while not gate["go"]:
            time.sleep(0.01)
        p.show_content("Search", "found it")

    reg.user_turn("search for the drawing")
    job = lifecycle.within(reg.new("operate"), lifecycle.spawn, "Search", slow, player=player, reg=reg, box=box)
    assert job.status == EXECUTING
    listing = task_control.run({"action": "list"}, player)
    assert job.id in listing and "executing" in listing
    assert "Cancelled" in task_control.run({"action": "cancel"}, player)
    gate["go"] = True
    time.sleep(0.1)
    assert job.status == CANCELLED and player.shown == [] and voice.said == []

    done = lifecycle.spawn("Brief", lambda p: p.show_content("Morning brief", "agenda"),
                           player=player, reg=reg, box=box)
    assert wait_for(lambda: done.status == DELIVERED)
    reg.user_turn("something else")
    player.shown.clear()
    reply = task_control.run({"action": "show", "task": "brief"}, player)
    assert "back on the screen" in reply
    assert player.shown == [("Morning brief", "agenda")]


def test_brief_asked_to_be_read_is_read_when_ready(env, monkeypatch):
    from plugins import morning_brief

    _, _, voice = env
    monkeypatch.setattr(morning_brief, "build", lambda lang, drafts: "Standup at nine.\n---\n## Schedule")
    player = FakePlayer()
    job = morning_brief.start("English", True, player, read=True)
    assert wait_for(lambda: job.status == DELIVERED)
    assert player.shown and "Standup at nine" in voice.said[0]
    morning_brief._READ.clear()
