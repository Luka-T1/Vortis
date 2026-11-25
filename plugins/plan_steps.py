import threading

PLUGIN = {
    "name": "plan",
    "description": (
        "Use when one sentence holds several requests, or one request is a long job. Splits it "
        "into ordered steps, shows the plan as a checklist on the screen, starts the steps that "
        "need the Operator or deep analysis in the background, and tells you which quick steps "
        "to do yourself, in order. Pass the user's whole request with every detail."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "request": {"type": "STRING", "description": "The user's full request, in English"},
        },
        "required": ["request"],
    },
}


def _show(player, steps) -> None:
    from core import planner

    if player:
        try:
            player.show_content("Plan", planner.markdown(steps))
        except Exception:
            pass


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _work(steps: list, player) -> None:
    from core.operate import agent

    results = []
    for s in steps:
        if s["kind"] == "quick":
            continue
        s["status"] = "running"
        _show(player, steps)
        try:
            text = agent.run(s["text"], "", s["kind"] == "deep", lambda t: _log(player, t))
            spoken = text.partition("\n---")[0].strip()
            s["status"], s["note"] = "done", spoken[:160]
            results.append(f"{s['text']}: {spoken[:400]}")
        except Exception as e:
            s["status"], s["note"] = "failed", str(e)[:120]
            results.append(f"{s['text']}: failed ({e})")
        _show(player, steps)
    say = getattr(player, "request_say", None) if player else None
    if callable(say) and results:
        say("[PLAN] The background steps of the plan are finished. Tell the user the results in "
            "English, briefly, one sentence each:\n" + "\n".join(f"- {r}" for r in results))


def run(parameters: dict, player=None, session_memory=None) -> str:
    request = str(parameters.get("request") or "").strip()
    if not request:
        return "I need the request first."
    try:
        from core import first_steps, planner

        steps = planner.plan(request)
        _show(player, steps)
        quick = [s for s in steps if s["kind"] == "quick"]
        heavy = [s for s in steps if s["kind"] != "quick"]
        if heavy:
            first_steps.mark("operator")
            threading.Thread(target=_work, args=(steps, player), daemon=True, name="plan").start()
        parts = [f"The plan has {len(steps)} step{'s' if len(steps) != 1 else ''} and is on the screen. "
                 "First say a short acknowledgement of a few words, such as 'On it.'"]
        if quick:
            parts.append("Then do these yourself now, in this order: "
                         + "; ".join(f"{i}. {s['text']}" for i, s in enumerate(quick, 1)) + ".")
        if heavy:
            parts.append("Running in the background, you will be told the results: "
                         + "; ".join(s["text"] for s in heavy) + ".")
        return " ".join(parts)
    except Exception as e:
        return f"The plan could not be made: {e}"
