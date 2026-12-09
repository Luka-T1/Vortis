from __future__ import annotations

import threading
from typing import Callable

LESSON_PROMPT = (
    "You are a patient, precise tutor. Build a short lesson that makes the topic easy to "
    "understand, for a university student. Split it into {steps} small steps that build on each "
    "other, from the core idea to the detail. Every fact must be correct; if the student gave "
    "material, follow it and its notation. Write in {lang}. Formulas in plain Unicode (∇f, x², √, ≤), "
    "never LaTeX.\n"
    "Each step gets ONE visual that makes it click, chosen from:\n"
    "- function: a formula of x, or of x and y for level curves, with x_from and x_to; write "
    "visual formulas in ASCII (x^2 + y^2, sqrt(x), sin(x - t));\n"
    "- animation: a formula of x and t that moves, for a process that changes over time;\n"
    "- diagram: up to 10 short labelled boxes and arrows (with optional arrow labels) for "
    "concepts, causes, stages, processes and relations in any subject;\n"
    "- none, when a picture would not help.\n"
    "Answer with JSON only:\n"
    "{{\"title\": str, \"steps\": [{{\"title\": str, \"text\": \"Markdown, at most 120 words\", "
    "\"say\": \"one or two spoken sentences that teach the step\", \"check\": \"one short question "
    "that tests understanding\", \"visual\": {{\"kind\": \"function|animation|diagram|none\", "
    "\"title\": str, \"expressions\": str, \"expression\": str, \"x_from\": number, \"x_to\": number, "
    "\"nodes\": [str], \"edges\": [[from, to, label]]}}}}]}}"
)
MAX_STEPS = 8

_lock = threading.Lock()
_lesson: dict = {}


def _language() -> str:
    from core import session_rules

    return session_rules.language() or "English"


def _lesson_json(text: str) -> dict | None:
    from core import models

    data = models.parse_json(text)
    if isinstance(data, dict) and isinstance(data.get("steps"), list) and data["steps"]:
        return data
    return None


def make(topic: str, material: str = "", steps: int = 5, deep: bool = False,
         ask: Callable[[str, str], str] | None = None) -> dict:
    from core import models

    steps = max(2, min(MAX_STEPS, int(steps or 5)))
    system = LESSON_PROMPT.format(steps=steps, lang=_language())
    prompt = f"Topic: {topic}" + (f"\n\nStudent's material:\n{material[:6000]}" if material else "")
    if ask is None:
        level = models.HARD if deep else models.NORMAL
        cascade = models.Cascade(label="study")
        tried: list[str] = []
        misses: dict[str, int] = {}
        data = None
        for _ in range(6):
            text = cascade.text(system, prompt, level=level, job="study lesson", timeout=150, skip=tuple(tried))
            data = _lesson_json(text)
            if data is not None:
                break
            rung = models.last_rung()
            if not rung:
                break
            misses[rung] = misses.get(rung, 0) + 1
            if misses[rung] >= 2:
                tried.append(rung)
    else:
        data = _lesson_json(ask(system, prompt))
    if data is None:
        raise ValueError("the lesson came back without steps")
    clean = []
    for s in data["steps"][:MAX_STEPS]:
        if not isinstance(s, dict) or not str(s.get("text") or "").strip():
            continue
        clean.append({
            "title": str(s.get("title") or "")[:60],
            "text": str(s.get("text") or "")[:2500],
            "say": str(s.get("say") or "")[:500],
            "check": str(s.get("check") or "")[:200],
            "visual": s.get("visual") if isinstance(s.get("visual"), dict) else {"kind": "none"},
        })
    if not clean:
        raise ValueError("the lesson came back without usable steps")
    return {"title": str(data.get("title") or topic)[:60], "topic": topic, "steps": clean, "index": 0}


def render_visual(v: dict):
    from core import diagram, visual

    kind = str(v.get("kind") or "none").lower()
    title = str(v.get("title") or "")
    if kind == "function" and v.get("expressions"):
        return visual.plot_function(str(v["expressions"]), v.get("x_from"), v.get("x_to"), title)
    if kind == "animation" and v.get("expression"):
        return visual.animate_function(str(v["expression"]), v.get("x_from"), v.get("x_to"), 4.0, title)
    if kind == "diagram" and v.get("nodes"):
        return diagram.render(v["nodes"], v.get("edges") or [], title)
    return None


def set_lesson(lesson: dict) -> None:
    global _lesson
    with _lock:
        _lesson = lesson


def current() -> dict:
    with _lock:
        return dict(_lesson)


def move(delta: int) -> dict | None:
    with _lock:
        if not _lesson:
            return None
        i = _lesson["index"] + delta
        if i < 0 or i >= len(_lesson["steps"]):
            return None
        _lesson["index"] = i
        return _lesson["steps"][i]


def end() -> None:
    set_lesson({})


def show(player, log: Callable[[str], None] = print) -> str:
    lesson = current()
    if not lesson:
        return "No lesson is open."
    i = lesson["index"]
    step = lesson["steps"][i]
    head = f"{lesson['title']} · {i + 1}/{len(lesson['steps'])}"
    body = f"## {step['title']}\n\n{step['text']}"
    if step["check"]:
        body += f"\n\n**Provera / Check:** {step['check']}"
    note = ""
    try:
        path = render_visual(step["visual"])
        if path and player:
            player.show_image(str(path), step["visual"].get("title") or step["title"])
    except Exception as e:
        log(f"[Study] visual skipped: {e}")
        note = " The picture for this step could not be drawn; teach it from the text."
    if player:
        player.show_content(head, body)
    last = i + 1 >= len(lesson["steps"])
    return (f"Step {i + 1} of {len(lesson['steps'])} is on the screen.{note} Teach it now in a few "
            f"spoken sentences: {step['say']} Then ask: {step['check']} Wait for the answer; judge it "
            f"against the step and correct gently only if it is wrong. "
            + ("This is the last step; offer a short recap." if last else
               "Call study with action next when the user is ready."))
