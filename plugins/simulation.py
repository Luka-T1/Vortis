PLUGIN = {
    "name": "simulation",
    "description": (
        "Interactive 3D simulation of a living organism (a cell colony that feeds, divides, dies, "
        "mutates and can evolve resistance) on the screen and the TV, with sliders and live graphs "
        "the user can also move by hand. action=start opens it, optionally with a preset (bacteria, "
        "yeast, tumor, biofilm) and parameters; action=set changes parameters while it runs "
        "(division, death, nutrient, diffusion, uptake, temperature, optimum, mutation, toxin, "
        "adhesion, max_cells, speed) without restarting; action=status says what the simulation shows "
        "right now; action=predict says what these parameters should lead to; action=control does "
        "pause, resume, reset, food (show the food field), cut (cut the colony in half) or "
        "preset:<name>; action=show brings it back; action=stop closes it."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | set | status | predict | control | show | stop"},
            "preset": {"type": "STRING", "description": "bacteria | yeast | tumor | biofilm"},
            "params": {"type": "STRING", "description": "Parameters as name=value pairs, for example "
                                                        "temperature=42, toxin=0.3"},
            "command": {"type": "STRING", "description": "For control: pause, resume, reset, food, cut, preset:<name>"},
            "hours": {"type": "NUMBER", "description": "For predict: how many simulated hours, default 48"},
        },
        "required": ["action"],
    },
}

_last = {"html": "", "title": ""}


def _pairs(text: str) -> dict:
    out = {}
    for part in str(text or "").replace(";", ",").split(","):
        name, sep, value = part.partition("=")
        if not sep:
            name, _, value = part.strip().rpartition(" ")
        name, value = name.strip(), value.strip()
        if name and value:
            out[name] = value
    return out


def _apply(changes: dict) -> tuple[dict, list[str]]:
    from core import organism

    good, bad = {}, []
    for name, value in changes.items():
        k = organism.key(name)
        try:
            if not k:
                raise ValueError
            good[k] = organism.clamp(k, value)
        except (TypeError, ValueError):
            bad.append(str(name))
    return good, bad


def _show(title: str, markup: str) -> None:
    from gui import web_hud

    web_hud.show_doc(title, tag="SIM", html=markup)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import lab, organism

    action = str(parameters.get("action") or "").strip().lower()
    cur = lab.current()
    if action == "start":
        preset = str(parameters.get("preset") or "").strip().lower()
        if preset and preset not in organism.PRESETS:
            return f"Unknown preset {preset}; use {', '.join(organism.PRESETS)}."
        changes, bad = _apply(_pairs(parameters.get("params")))
        p = organism.build(preset, changes)
        title = organism.PRESETS.get(preset, {}).get("label", "Living organism")
        meta = {"title": title, "spec": organism.PARAMS,
                "presets": organism.PRESETS, "note": organism.describe(p)}
        opened = lab.open_lab("organism", p, meta)
        _last.update(html=opened["html"], title=f"SIMULATION · {title}")
        _show(_last["title"], opened["html"])
        msg = f"The {title.lower()} simulation is running on the screen. {organism.describe(p)}"
        if bad:
            msg += f" I ignored unknown parameters: {', '.join(bad)}."
        return msg + " Say it in two short sentences."
    if not cur or cur.get("kind") != "organism":
        return "No simulation is open. Start one first."
    if action == "set":
        changes, bad = _apply(_pairs(parameters.get("params")))
        if not changes:
            return "Which parameter and value? For example temperature=42."
        p = lab.set_params(changes)
        said = ", ".join(f"{organism.PARAMS[k]['label'].lower()} {v:g}" for k, v in changes.items())
        msg = f"Set {said}. {organism.describe(p)}"
        return msg + (f" Unknown: {', '.join(bad)}." if bad else "")
    if action == "status":
        tel = cur.get("telemetry") or {}
        if not tel:
            return "The simulation has not reported yet; it may not be visible on the screen."
        return organism.explain_telemetry(tel)
    if action == "predict":
        return organism.describe(cur["params"], float(parameters.get("hours") or 48))
    if action == "control":
        cmd = str(parameters.get("command") or "").strip().lower()
        allowed = {"pause", "resume", "reset", "food", "cut"}
        if cmd not in allowed and not (cmd.startswith("preset:") and cmd[7:] in organism.PRESETS):
            return "command must be pause, resume, reset, food, cut or preset:<name>."
        lab.command(cmd)
        return f"Done: {cmd}."
    if action == "show":
        if _last["html"]:
            _show(_last["title"], _last["html"])
            return "The simulation is back on the screen; it restarted from the current parameters."
        return "Nothing to show."
    if action == "stop":
        lab.close()
        from gui import web_hud

        doc = web_hud.STATE.get("doc") or {}
        if doc.get("tag") == "SIM":
            web_hud.close_doc()
        return "Closed the simulation."
    return "action must be start, set, status, predict, control, show or stop."
