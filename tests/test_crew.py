import json
import threading
import time

import pytest

from core import crew, models, specialists


def spec(name, title, triggers):
    return specialists.Specialist(name=name, title=title, description=f"{title} work", triggers=triggers,
                                  instructions="x")


ROSTER = {"structures": spec("structures", "Structures", ["stress", "beam"]),
          "materials": spec("materials", "Materials", ["steel", "alloy"]),
          "business": spec("business", "Business", ["cost", "price"])}


class FakeDesk:
    def __init__(self, answers=None, fail=(), delay=0.0):
        self.roster = ROSTER
        self.answers = answers or {}
        self.fail = set(fail)
        self.delay = delay
        self.calls = []
        self.live = 0
        self.peak = 0
        self.lock = threading.Lock()

    def ask(self, name, question, *, keep=True, log=print, level="", skip=()):
        with self.lock:
            self.calls.append({"name": name, "question": question, "level": level, "skip": skip})
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            time.sleep(self.delay)
            models.note_rung("gemini")
            if name in self.fail:
                raise RuntimeError("model down")
            return self.answers.get(name, f"{name} answer"), True
        finally:
            with self.lock:
                self.live -= 1


class FakeCascade:
    def __init__(self, plan, review=None, final="final answer"):
        self.plan = plan
        self.reviews = list(review or [])
        self.final = final
        self.jobs = []

    def text(self, system, prompt, *, level="", job="", **kw):
        self.jobs.append((job, level))
        if job == "crew lead":
            return self.plan if isinstance(self.plan, str) else json.dumps(self.plan)
        if job == "crew review":
            return json.dumps(self.reviews.pop(0) if self.reviews else {"approved": True, "issues": []})
        return self.final


PLAN = {"summary": "check the beam, the steel and the cost", "steps": [
    {"id": "s1", "specialist": "materials", "task": "pick the steel", "needs": [], "difficulty": "easy"},
    {"id": "s2", "specialist": "structures", "task": "check the stress", "needs": ["s1"], "difficulty": "hard"},
    {"id": "s3", "specialist": "business", "task": "estimate the cost", "needs": [], "difficulty": "normal"}]}


def test_plan_is_cleaned_against_the_roster():
    raw = [{"id": "a", "specialist": "Structures", "task": "t1", "needs": ["zz", "a"]},
           {"id": "a", "specialist": "nobody", "task": "steel choice", "needs": ["a"], "difficulty": "HARD"},
           {"specialist": "business", "task": ""}, "junk"]
    c = crew.Crew(desk=FakeDesk(), cascade=FakeCascade(PLAN), log=lambda *_: None)
    steps = c.clean(raw, ROSTER, "goal")
    assert [s.specialist for s in steps] == ["structures", "materials"]
    assert steps[0].needs == []
    assert steps[1].id != "a" and steps[1].needs == ["a"] and steps[1].difficulty == "hard"


def test_bad_plan_falls_back_to_one_specialist():
    c = crew.Crew(desk=FakeDesk(), cascade=FakeCascade("I cannot plan"), log=lambda *_: None)
    summary, steps = c.plan("what stress does the beam take")
    assert [s.specialist for s in steps] == ["structures"]


def test_runs_dependencies_in_order_and_independent_steps_together():
    desk = FakeDesk(delay=0.15)
    updates = []
    c = crew.Crew(desk=desk, cascade=FakeCascade(PLAN), log=lambda *_: None, on_update=updates.append)
    out = c.run("design a beam")
    assert out["text"] == "final answer"
    order = [x["name"] for x in desk.calls]
    assert order.index("materials") < order.index("structures")
    assert desk.peak >= 2
    s2 = next(x for x in desk.calls if x["name"] == "structures")
    assert "materials answer" in s2["question"] and s2["level"] == "hard"
    assert all(s["status"] == "done" and s["rung"] == "gemini" for s in out["steps"])
    assert updates[-1][0]["status"] == "done"


def test_review_sends_a_step_back_on_a_harder_level_and_another_model():
    review = [{"approved": False, "issues": [{"step": "s3", "problem": "no currency"}, {"step": "s9", "problem": "x"}]}]
    desk = FakeDesk()
    c = crew.Crew(desk=desk, cascade=FakeCascade(PLAN, review), log=lambda *_: None)
    out = c.run("design a beam")
    reworked = [x for x in desk.calls if x["name"] == "business"]
    assert len(reworked) == 2
    assert reworked[1]["level"] == models.HARD and reworked[1]["skip"] == ("gemini",)
    assert "no currency" in reworked[1]["question"] and "business answer" in reworked[1]["question"]
    assert out["rounds"] == 2
    assert next(s for s in out["steps"] if s["id"] == "s3")["rounds"] == 2


def test_failed_step_blocks_its_dependants_and_is_retried():
    desk = FakeDesk(fail={"materials"})
    c = crew.Crew(desk=desk, cascade=FakeCascade(PLAN), log=lambda *_: None)
    out = c.run("design a beam")
    by = {s["id"]: s for s in out["steps"]}
    assert by["s1"]["status"] == "failed" and by["s1"]["rounds"] == 2
    assert by["s2"]["status"] == "failed" and "builds on" in by["s2"]["error"]
    assert by["s3"]["status"] == "done"
    assert not any(x["name"] == "structures" for x in desk.calls)


def test_cancel_stops_the_run():
    stop = threading.Event()
    desk = FakeDesk(delay=0.2)
    c = crew.Crew(desk=desk, cascade=FakeCascade(PLAN), log=lambda *_: None)
    threading.Timer(0.05, stop.set).start()
    with pytest.raises(crew.Cancelled):
        c.run("design a beam", cancel=stop)
    assert not any(x["name"] == "structures" for x in desk.calls)


def test_single_step_returns_the_specialist_answer_as_is():
    plan = {"steps": [{"id": "s1", "specialist": "business", "task": "cost", "needs": []}]}
    cascade = FakeCascade(plan)
    out = crew.Crew(desk=FakeDesk(), cascade=cascade, log=lambda *_: None).run("cost")
    assert out["text"] == "business answer"
    assert ("crew answer", models.EASY) not in cascade.jobs
