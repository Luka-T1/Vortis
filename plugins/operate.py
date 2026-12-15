from core import lifecycle

PLUGIN = {
    "name": "operate",
    "description": (
        "Hand a multi-step job to the Operator, a strong agent that can search the whole "
        "computer for files and read their content, run PowerShell, look at the screen and "
        "click or type on it, and then reach a conclusion. Use it when the user asks you to "
        "find a document, work something out from files or from what is on the screen, check "
        "the state of a project, or do something on the computer that no single tool covers. "
        "Pass the complete task with every detail the user gave. It returns at once and works "
        "in the background: tell the user in a few words that you are on it. The result is shown "
        "on screen and you will be asked to say it. Set deep to true only for hard engineering "
        "or analysis work. Not for small talk, time, weather, opening one app or a single quick "
        "command."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "The full task, with all details and names the user gave"},
            "language": {"type": "STRING", "description": "The language the user is speaking, e.g. English"},
            "deep": {"type": "BOOLEAN", "description": "True for the strongest model, slower"},
        },
        "required": ["task"],
    },
}


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _work(task: str, language: str, deep: bool, player) -> None:
    from core import sensors
    from core.operate import agent

    lang = "English"
    job = lifecycle.current()
    sensors.start("operator", "screen",
                  stop=(lambda: lifecycle.registry().cancel(job, "stopped by the user")) if job else None)
    try:
        text = agent.run(task, language, deep, lambda t: _log(player, t))
    except Exception as e:
        if job is not None and job.cancelled:
            _log(player, "SYS: operator stopped")
            return
        from core.basics import plain

        print(f"[Operate] failed: {e}")
        _log(player, f"SYS: operator: {plain.reason(e)}")
        _say(player, f"Zadatak nije uspeo. Reci korisniku na srpskom tačno ovu rečenicu i ništa više: „{plain.sorry(e)}“")
        return
    finally:
        sensors.stop("operator")
    from core.charts import extract, render

    body, charts = extract(text)
    spoken, _, detail = body.partition("\n---")
    spoken, detail = spoken.strip(), detail.strip()
    if player:
        try:
            player.show_content("Operator", detail or body)
        except Exception:
            pass
        for spec in charts[:1]:
            try:
                player.show_image(str(render(spec)), str(spec.get("title") or "Chart"))
            except Exception as e:
                _log(player, f"SYS: chart failed: {e}")
    _say(player, (
        f"The task \"{task[:200]}\" is finished and the result is on the screen. "
        f"Say this result to the user now, naturally, in {lang}, without adding to it: "
        f"{spoken or detail[:600]}"))


def _known(task: str) -> str:
    from core import last_utterance
    from core.basics import answers, service
    from core.basics.match import READ, match

    for text in (last_utterance.latest(), task):
        hit = match(text)
        if hit is not None and hit.kind == READ:
            try:
                said = answers.answer(hit)
            except Exception as e:
                print(f"[Operate] basics {hit.name}: {type(e).__name__}: {e}")
                continue
            if said:
                return f"{service.GIVEN}„{service.shorten(said)}“"
    return ""


def run(parameters: dict, player=None, session_memory=None) -> str:
    task = str(parameters.get("task") or "").strip()
    if not task:
        return "I need the task first."
    language = str(parameters.get("language") or "").strip()
    deep = bool(parameters.get("deep"))
    known = _known(task)
    if known:
        return known
    from core import usage

    if not deep and usage.banal(task, 7):
        return ("This is a single quick action. Do it yourself with your own tools now, "
                "and do not hand it to the Operator.")

    def start() -> str:
        _log(player, f"SYS: operator started: {task[:120]}")
        lifecycle.spawn("Operator", _work, task, language, deep, player=player, name="operator")
        return ("Started. The Operator is working on it in the background and the result will "
                "be shown on screen and handed to you to say. Tell the user in a few words that "
                "you are on it.")

    model = "opus" if deep else "sonnet"
    return usage.gate("operate", model, usage.estimate("operate", model), task, start)
