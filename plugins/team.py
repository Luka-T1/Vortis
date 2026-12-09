import threading

from core import crew, specialists

PLUGIN = {
    "name": "team",
    "description": (
        "Put a team of specialist agents on a goal that spans several fields or needs several pieces of work: "
        "a lead splits it into steps, gives each step to the right specialist, runs independent steps at the "
        "same time, has the work reviewed, sends weak steps back once, and writes one combined answer. Use it "
        "for projects and multi-part questions (\"design the bracket and check the stress and the cost\", "
        "\"plan the study week\"), or when the user says team or crew. Use specialist for a question one "
        "field answers. The cheaper models do the work; Claude only steps in for hard parts. It returns at "
        "once and works in the background: tell the user in a few words that the team is on it. The answer "
        "is shown on screen and you will be asked to say it. mode=cancel stops the running team."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "goal": {"type": "STRING", "description": "The whole goal with every number and detail the user gave"},
            "specialists": {"type": "STRING", "description": "Optional comma-separated specialists to limit the team to"},
            "mode": {"type": "STRING", "description": "run (default) or cancel"},
        },
        "required": [],
    },
}

_runs: dict[int, threading.Event] = {}
_lock = threading.Lock()


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(f"SYS: {text}")
        except Exception:
            pass


def _progress(player):
    seen: dict[str, str] = {}

    def update(steps: list[dict]) -> None:
        for s in steps:
            key = f"{s['status']}:{s['rung']}"
            if seen.get(s["id"]) != key:
                seen[s["id"]] = key
                on = f" on {s['rung']}" if s["rung"] and s["status"] == "done" else ""
                _log(player, f"team {s['id']} {s['specialist']}: {s['status']}{on}")
    return update


def _work(goal: str, names: list[str], player, stop: threading.Event) -> None:
    try:
        result = crew.Crew(log=lambda m: _log(player, m), on_update=_progress(player)).run(goal, names, stop)
    except crew.Cancelled:
        _log(player, "team stopped")
        return
    except Exception as e:
        _log(player, f"team failed: {e}")
        specialists.say(player, f"The team could not finish ({e}). Tell the user briefly.")
        return
    finally:
        with _lock:
            _runs.pop(id(stop), None)
    specialists.present(player, "Team", goal, result["text"])


def run(parameters: dict, player=None, session_memory=None) -> str:
    mode = str(parameters.get("mode") or "run").strip().lower()
    if mode == "cancel":
        with _lock:
            events = list(_runs.values())
        for ev in events:
            ev.set()
        return "Stopped the team." if events else "No team is working right now."
    goal = str(parameters.get("goal") or "").strip()
    if not goal:
        return "I need the goal first."
    roster = specialists.desk().roster
    if not roster:
        return "No specialists are installed."
    names = []
    for part in str(parameters.get("specialists") or "").replace(";", ",").split(","):
        name = specialists.resolve(part, roster)
        if name and name not in names:
            names.append(name)
    stop = threading.Event()
    with _lock:
        _runs[id(stop)] = stop
    _log(player, f"team: {goal[:120]}")
    threading.Thread(target=_work, args=(goal, names, player, stop), daemon=True, name="team").start()
    return "The team is on it. Tell the user in a few words; the answer comes on screen when it is ready."
