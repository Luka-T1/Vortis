import threading
import time

import pytest

from core import lifecycle
from core.delivery import Outbox
from core.lifecycle import (ACKNOWLEDGED, CANCELLED, COMPLETED, DELIVERED, EXECUTING, FAILED,
                            RECEIVED, REQUIRES_USER_INPUT, InvalidTransition, Registry)


class FakePlayer:
    def __init__(self):
        self.shown = []
        self.logs = []

    def show_content(self, title, text):
        self.shown.append((title, text))

    def write_log(self, text):
        self.logs.append(text)


class Voice:
    def __init__(self, up=True):
        self.up = up
        self.said = []
        self.lock = threading.Lock()

    def say(self, text):
        with self.lock:
            if not self.up:
                return False
            self.said.append(text)
            return True


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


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


def test_linear_lifecycle_and_completed_is_not_delivered(env):
    reg, box, voice = env
    job = reg.new("lookup")
    assert job.status == RECEIVED
    reg.acknowledge(job)
    reg.start(job)
    assert job.status == EXECUTING
    reg.complete(job, "42")
    assert job.status == COMPLETED and job.delivered_at == 0.0
    assert reg.delivered(job)
    assert job.status == DELIVERED
    assert [h[1] for h in job.history] == [RECEIVED, ACKNOWLEDGED, EXECUTING, COMPLETED, DELIVERED]


def test_illegal_transitions_are_refused(env):
    reg, _, _ = env
    job = reg.new("x")
    with pytest.raises(InvalidTransition):
        reg.move(job, DELIVERED)
    reg.start(job)
    reg.complete(job, "r")
    with pytest.raises(InvalidTransition):
        reg.move(job, EXECUTING)
    assert not reg.cancel(job)


def test_every_request_gets_its_own_id_and_context(env):
    reg, _, _ = env
    shared = {"instructions": ["brief"]}
    a = reg.new("brief", context=shared)
    b = reg.new("find document", context=shared)
    a.context["instructions"].append("keep it short")
    assert a.id != b.id
    assert b.context == {"instructions": ["brief"]}
    assert shared == {"instructions": ["brief"]}


def test_requires_user_input_then_resumes(env):
    reg, _, _ = env
    job = reg.new("book table")
    reg.start(job)
    reg.ask_user(job, "Which day?")
    assert job.status == REQUIRES_USER_INPUT and job.question == "Which day?"
    reg.start(job)
    assert job.status == EXECUTING


def test_background_result_is_delivered_without_a_new_prompt(env):
    reg, box, voice = env
    player = FakePlayer()
    release = threading.Event()

    def work(p):
        release.wait(2)
        p.show_content("Morning brief", "## Schedule\n- 9:00 standup")
        p.request_say("The morning brief is ready. Read this: standup at nine.")

    reg.user_turn("prepare my morning brief")
    owner = reg.new("morning_brief")
    job = lifecycle.within(owner, lifecycle.spawn, "Morning brief", work, player=player, reg=reg, box=box)
    assert job is owner and job.detached and job.status == EXECUTING
    release.set()
    assert wait_for(lambda: job.status == DELIVERED)
    assert player.shown == [("Morning brief", "## Schedule\n- 9:00 standup")]
    assert len(voice.said) == 1 and "standup at nine" in voice.said[0]
    assert "TASK RESULT" in voice.said[0]


def test_delivery_waits_for_the_session_and_happens_once(env):
    reg, box, voice = env
    voice.up = False
    ready = {"ok": False}
    box.bind(sink=voice.say, ready=lambda: ready["ok"])
    job = reg.new("analysis")
    reg.start(job)
    reg.complete(job, "the beam holds")
    lifecycle.settle(job, reg, box)
    time.sleep(0.1)
    assert job.status == COMPLETED and voice.said == []
    ready["ok"] = True
    time.sleep(0.1)
    assert job.status == COMPLETED
    voice.up = True
    assert wait_for(lambda: job.status == DELIVERED)
    time.sleep(0.1)
    assert len(voice.said) == 1 and "the beam holds" in voice.said[0]


def test_failure_is_reported(env):
    reg, box, voice = env

    def work(p):
        raise RuntimeError("calendar unreachable")

    job = lifecycle.spawn("Morning brief", work, player=FakePlayer(), reg=reg, box=box)
    assert wait_for(lambda: job.failure_reported)
    assert job.status == FAILED and "calendar unreachable" in job.error
    assert len(voice.said) == 1 and "calendar unreachable" in voice.said[0]


def test_on_error_message_replaces_the_generic_one(env):
    reg, box, voice = env

    def work(p):
        raise RuntimeError("no model answered")

    job = lifecycle.spawn("Brief", work, player=FakePlayer(), reg=reg, box=box,
                          on_error=lambda e: f"The brief could not be prepared ({e}).")
    assert wait_for(lambda: job.failure_reported)
    assert len(voice.said) == 1 and "could not be prepared (no model answered)" in voice.said[0]


def test_cancelled_job_never_reaches_the_user(env):
    reg, box, voice = env
    player = FakePlayer()
    go = threading.Event()

    def work(p):
        go.wait(2)
        p.show_content("Brief", "old")
        p.request_say("read the brief")

    job = lifecycle.spawn("Brief", work, player=player, reg=reg, box=box)
    assert reg.cancel(job, "user said stop")
    go.set()
    time.sleep(0.2)
    assert job.status == CANCELLED
    assert player.shown == [] and voice.said == []


def test_a_result_is_shown_even_when_the_user_has_said_something_since(env):
    reg, box, voice = env
    player = FakePlayer()
    go = threading.Event()

    def brief(p):
        go.wait(2)
        p.show_content("Morning brief", "schedule")

    reg.user_turn("morning brief")
    owner = reg.new("morning_brief")
    job = lifecycle.within(owner, lifecycle.spawn, "Morning brief", brief, player=player, reg=reg, box=box)
    reg.user_turn("find the gearbox drawing")
    newer = reg.new("find_file")
    reg.start(newer)
    go.set()
    assert wait_for(lambda: job.status == DELIVERED)
    assert player.shown == [("Morning brief", "schedule")]
    assert len(voice.said) == 1 and "moved on" in voice.said[0]
    assert "already on the screen" in voice.said[0]
    assert reg.active() is newer
    assert lifecycle.replay(job, player)
    assert player.shown == [("Morning brief", "schedule")] * 2


def test_work_nobody_asked_for_stays_off_the_screen(env):
    reg, box, voice = env
    player = FakePlayer()
    job = reg.new("watcher", foreground=False)
    lifecycle.JobPlayer(job, player, reg, box).show_content("Watcher", "x")
    assert player.shown == [] and job.views


def test_finished_job_that_said_nothing_still_reports(env):
    reg, box, voice = env

    def work(p):
        p.write_log("SYS: computed the totals")

    job = lifecycle.spawn("Totals", work, player=FakePlayer(), reg=reg, box=box)
    assert wait_for(lambda: job.status == DELIVERED)
    assert len(voice.said) == 1 and "Totals" in voice.said[0]


def test_a_new_request_is_not_the_old_job(env):
    reg, box, _ = env
    reg.user_turn("brief")
    first = reg.new("morning_brief")
    lifecycle.within(first, lifecycle.spawn, "Brief", lambda p: None, player=FakePlayer(), reg=reg, box=box)
    assert wait_for(lambda: first.status == DELIVERED)
    second = lifecycle.within(first, lifecycle.spawn, "Search", lambda p: None,
                              player=FakePlayer(), reg=reg, box=box)
    assert second is not first and second.title == "Search"


def test_deliveries_are_serialised_in_order(env):
    reg, box, voice = env
    jobs = []
    for n in range(5):
        j = reg.new(f"job {n}")
        reg.start(j)
        reg.complete(j, f"result {n}")
        jobs.append(j)
        lifecycle.settle(j, reg, box)
    assert wait_for(lambda: all(j.status == DELIVERED for j in jobs))
    order = [next(i for i in range(5) if f"result {i}" in s) for s in voice.said]
    assert order == [0, 1, 2, 3, 4]
