"""The task strip in the corner of the HUD."""
from core import lifecycle, task_strip


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def make():
    clock = Clock()
    return lifecycle.Registry(clock=clock), clock


def rows(reg, clock, tasks=()):
    return task_strip.snapshot(reg, list(tasks), clock.now)["rows"]


def background(reg, title):
    job = reg.new(title, origin="background")
    job.detached = True
    reg.start(job)
    return job


def test_nothing_running_is_an_empty_strip():
    reg, clock = make()
    assert task_strip.snapshot(reg, [], clock.now) == {"rows": [], "more": 0}


def test_a_running_job_shows_its_latest_step_and_no_invented_percentage():
    reg, clock = make()
    job = background(reg, "Market analysis")
    reg.report(job, "Reading prices")
    reg.report(job, "Comparing sources")
    clock.now += 130
    assert rows(reg, clock) == [["Market analysis", "RUNNING", "Comparing sources", -1, "2 MIN"]]


def test_a_quick_tool_call_never_flashes_but_a_slow_one_shows():
    reg, clock = make()
    job = reg.new("web_search")
    reg.start(job)
    assert rows(reg, clock) == []
    clock.now += 5
    assert rows(reg, clock)[0][:2] == ["web search", "RUNNING"]
    reg.complete(job, "ok")
    assert rows(reg, clock) == []


def test_the_end_is_shown_briefly_and_late_delivery_does_not_bring_it_back():
    reg, clock = make()
    job = background(reg, "Brief")
    reg.complete(job, "text")
    assert rows(reg, clock)[0][1] == "DONE"
    clock.now += task_strip.DONE_FOR + 1
    reg.delivered(job)
    assert rows(reg, clock) == []


def test_a_failure_says_why_and_stays_longer():
    reg, clock = make()
    reg.fail(background(reg, "Export"), "The disk is full")
    clock.now += task_strip.DONE_FOR + 1
    assert rows(reg, clock) == [["Export", "FAILED", "The disk is full", -1, ""]]
    clock.now += task_strip.FAILED_FOR
    assert rows(reg, clock) == []


def test_a_question_comes_first_and_the_rest_are_counted():
    reg, clock = make()
    asking = background(reg, "Drawing")
    reg.ask_user(asking, "Which sheet size?")
    for i in range(4):
        background(reg, f"Job {i}")
    snap = task_strip.snapshot(reg, [], clock.now)
    assert snap["rows"][0][:3] == ["Drawing", "NEEDS YOU", "Which sheet size?"]
    assert len(snap["rows"]) == task_strip.MAX_ROWS and snap["more"] == 2


def test_engine_tasks_show_their_budget_and_the_queue():
    reg, clock = make()
    job = reg.new("Research", origin="engine", job_id="t1")
    reg.start(job)
    tasks = [
        {"id": "t1", "title": "Research", "status": "running", "budget": {"rounds": 12}, "used": {"rounds": 3}},
        {"id": "t2", "title": "Next one", "status": "queued", "budget": {"rounds": 12}, "used": {"rounds": 0}},
        {"id": "t3", "title": "Tomorrow", "status": "scheduled"},
    ]
    assert [(r[0], r[1], r[3]) for r in rows(reg, clock, tasks)] == [
        ("Research", "RUNNING", 0.25), ("Next one", "QUEUED", 0)]


def test_closing_the_window_leaves_the_strip_alone():
    from core import hud_views
    from core.hud_state import STATE

    before = {k: STATE.get(k) for k in ("doc", "views", "task_strip")}
    strip = {"rows": [["Research", "RUNNING", "", -1, "1 MIN"]], "more": 0}
    STATE.update(doc={"id": 1, "title": "Brief"}, views=[], task_strip=strip)
    try:
        hud_views.close_all()
        assert STATE.get("doc") is None and STATE.get("task_strip") == strip
    finally:
        STATE.update(**before)
