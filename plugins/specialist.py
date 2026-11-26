import threading

from core import specialists

_ROSTER = specialists.load()
_NAMES = ", ".join(f"{s.name} ({s.title})" for s in _ROSTER.values()) or "none"

PLUGIN = {
    "name": "specialist",
    "description": (
        "Ask a specialist agent on the user's Claude account. Specialists: " + _NAMES + ". "
        "Use it for engineering, science, math, software, business and study questions that need "
        "a field expert and exact numbers, and whenever the user names a specialist or field "
        "(\"ask the aero specialist\"). mode=ask sends the question to one specialist: pass its "
        "name, or leave it empty to let Vortis choose. mode=panel asks two to four specialists at "
        "once and combines their answers; use it when the user says panel, team or several "
        "opinions, or when a question spans fields. mode=list says who is available. mode=forget "
        "clears a specialist's memory of this conversation. It returns at once and works in the "
        "background: tell the user in a few words that the specialist is on it. The answer is "
        "shown on screen and you will be asked to say it. Use deep_think instead for general hard "
        "questions that fit no field."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "description": "ask (default), panel, list or forget"},
            "question": {"type": "STRING", "description": "The full question with every number and detail the user gave"},
            "specialist": {"type": "STRING", "description": "Specialist name for ask or forget; comma-separated names for panel; empty to choose automatically"},
            "depth": {"type": "STRING", "description": "normal (default) or deep for maximum care"},
        },
        "required": [],
    },
}


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


def present(player, title: str, question: str, text: str) -> None:
    from core.charts import extract, render

    body, charts = extract(text)
    spoken, _, detail = body.partition("\n---")
    spoken, detail = spoken.strip(), detail.strip()
    if player:
        try:
            player.show_content(title, detail or body)
        except Exception:
            pass
        for spec in charts[:2]:
            try:
                player.show_image(str(render(spec)), str(spec.get("title") or "Chart"))
            except Exception as e:
                _log(player, f"SYS: chart failed: {e}")
    _say(player, (
        f"The {title} answer to \"{question[:200]}\" is on the screen. Say this to the user now, "
        f"naturally, without adding to it: {spoken or detail[:600]}"))


def _work(mode: str, names: list[str], question: str, deep: bool, player) -> None:
    desk = specialists.desk()
    log = lambda m: _log(player, f"SYS: {m}")
    try:
        if mode == "panel":
            text = desk.panel(question, names, deep=deep, log=log)
            title = "Panel: " + ", ".join(desk.roster[n].title for n in names if n in desk.roster)
        else:
            text, _ = desk.ask(names[0], question, deep=deep, log=log)
            title = desk.roster[names[0]].title
    except Exception as e:
        _log(player, f"SYS: specialist failed: {e}")
        _say(player, f"The specialist could not finish ({e}). Tell the user briefly.")
        return
    present(player, title, question, text)


def _names(raw: str, roster) -> list[str]:
    out = []
    for part in (raw or "").replace(";", ",").split(","):
        name = specialists.resolve(part, roster)
        if name and name not in out:
            out.append(name)
    return out


def run(parameters: dict, player=None, session_memory=None) -> str:
    desk = specialists.desk()
    roster = desk.roster
    if not roster:
        return "No specialists are installed."
    mode = str(parameters.get("mode") or "ask").strip().lower()
    question = str(parameters.get("question") or "").strip()
    deep = str(parameters.get("depth") or "").lower().startswith("deep")
    names = _names(str(parameters.get("specialist") or ""), roster)

    if mode == "list":
        return "Specialists: " + "; ".join(f"{s.title}: {s.description}" for s in roster.values())
    if mode == "forget":
        desk.forget(names[0] if names else "")
        return "Done, that specialist starts fresh." if names else "Done, every specialist starts fresh."
    if not question:
        return "I need the question first."
    if mode == "panel":
        if len(names) < 2:
            names = (names + [n for n in specialists.pick(question, roster, k=4) if n not in names])[:3]
        if len(names) < 2:
            return "I could not tell which specialists fit. Name two or more."
    else:
        mode = "ask"
        if not names:
            names = specialists.pick(question, roster, k=1)
        if not names:
            return ("No specialist clearly fits this question. Ask the user which field it belongs to, "
                    "or use deep_think.")
    _log(player, f"SYS: {mode} {', '.join(names)}: {question[:120]}")
    threading.Thread(target=_work, args=(mode, names[:specialists.PANEL_MAX], question, deep, player),
                     daemon=True, name="specialist").start()
    who = ", ".join(roster[n].title for n in names[:specialists.PANEL_MAX])
    return (f"Started with {who}. The answer is worked out in the background, shown on screen and "
            f"handed to you to say when ready. Tell the user in a few words who is on it.")
