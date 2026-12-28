PLUGIN = {
    "name": "hud_panels",
    "description": (
        "Show, close and arrange what is on the Vortis screen (the HUD with the user's camera and hands). "
        "CLOSING: 'close the window', 'close the screen', 'close it', 'close what you just showed me', "
        "'zatvori to', 'zatvori prozor' always mean the thing on the Vortis screen: action close with panel "
        "empty. It closes whatever is on top: the morning brief, a document, picture, chart, video, quiz, "
        "3D part, camera or panel. Never use a Windows or browser tool for that unless the user names "
        "another program. "
        "Use action show for 'show the logger', 'show the devices', 'show the models', 'open the tasks', "
        "'show plugins' (panel: logger, devices, models, tasks, hands or plugins; errors and events mean "
        "logger; the plugins panel lists each plugin with what it does and whether it is on, and hides "
        "by itself after about 20 seconds). 'hide plugins' is action close with panel plugins. "
        "MOVING AND SIZING what is on the Vortis screen (a document or the 3D part): move with where "
        "left|right|center|up|down ('pomeri to levo', 'move it to the right'), bigger, smaller, normal ('uvećaj to', "
        "'make it bigger', 'vrati na normalno'), scroll with where up|down|top|bottom ('skroluj dole', 'scroll down', "
        "'na početak'), turn with where left|right|up|down for the 3D part ('okreni deo levo'). Leave panel empty for "
        "the one on top. For the modelling desk use the clay tool instead. "
        "'Show it again', 'vrati to na ekran' is action again; 'show the 3D part', 'pokaži hologram' is action part. "
        "fullscreen and window switch the Vortis window itself ('Jarvis, ceo ekran', 'vrati prozor'). "
        "To close one by name give panel ('logger', 'brief', 'video', '3d part'); panel all closes everything "
        "('close everything', 'zatvori sve'). Use holo_on for 'holo mode', "
        "'holo desk', 'turn on holo' and holo_off for 'leave holo mode'. The dock is the row of "
        "circles at the bottom of the holo desk (not the radial main menu, which is the main_menu tool): dock_add for 'put Google on the bar' or 'add Inventor "
        "to the dock' (give label plus url for a website or app for an allowed app or panel for a panel), "
        "dock_remove to take one off, dock_open for 'open Google' when Google is on the dock, "
        "dock_list to say what is on it, dock_reset to restore the defaults. "
        "Hands never open or close anything: only these voice commands do; hands move, size, turn and scroll."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["show", "close", "holo_on", "holo_off", "dock_add",
                                                  "dock_remove", "dock_open", "dock_list", "dock_reset", "move",
                                                  "bigger", "smaller", "normal", "scroll", "turn", "again", "part",
                                                  "fullscreen", "window"]},
            "where": {"type": "STRING", "enum": ["left", "right", "center", "up", "down", "top", "bottom"],
                      "description": "For move, scroll and turn"},
            "panel": {"type": "STRING", "description": "logger, devices, models, tasks, hands or plugins; for "
                                                        "close also a name, all, or empty for the one on top"},
            "label": {"type": "STRING", "description": "Name on the dock circle, e.g. GOOGLE"},
            "url": {"type": "STRING", "description": "Web address for a website shortcut"},
            "app": {"type": "STRING", "description": "Allowed app name for an app shortcut"},
        },
        "required": ["action"],
    },
}


def _open(item: dict) -> str:
    from core import hud_views

    if item["kind"] == "panel":
        return hud_views.show(item["target"])
    if item["kind"] == "app":
        from core.operate.apps import launch

        return launch({"name": item["target"]})
    import threading
    import webbrowser

    threading.Thread(target=webbrowser.open, args=(item["target"],), daemon=True).start()
    return f"Opening {item['label'].title()}."


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import hud_views
    from core.dock import dock
    from core.hud_state import STATE

    action = str(parameters.get("action") or "").lower()
    panel = str(parameters.get("panel") or "")
    label = str(parameters.get("label") or "")
    d = dock()
    if action == "show":
        out = hud_views.show(panel or label)
    elif action == "close":
        out = hud_views.close_said(panel or label, player)
    elif action in ("move", "bigger", "smaller", "normal", "scroll", "turn"):
        return hud_views.arrange(action, str(parameters.get("where") or ""), panel)
    elif action == "again":
        out = hud_views.show_again()
    elif action == "part":
        out = hud_views.show_part()
    elif action in ("fullscreen", "window"):
        act = getattr(player, "gesture_action", None) if player is not None else None
        if not act:
            return "The Vortis window is not available."
        act("window_big" if action == "fullscreen" else "window_small")
        return "Done. Say one or two words at most."
    elif action in ("holo_on", "holo_off"):
        out = hud_views.holo_desk(action == "holo_on")
    elif action == "dock_add":
        if parameters.get("url"):
            out = d.add(label or str(parameters["url"]), "url", str(parameters["url"]))
        elif parameters.get("app"):
            out = d.add(label or str(parameters["app"]), "app", str(parameters["app"]))
        elif hud_views.resolve(panel):
            out = d.add(label or panel, "panel", hud_views.resolve(panel))
        else:
            out = "Say what the shortcut opens: a web address, an allowed app or a panel."
    elif action == "dock_remove":
        out = d.remove(label)
    elif action == "dock_open":
        item = d.find(label)
        out = _open(item) if item else f"{label or 'That'} is not on the dock."
    elif action == "dock_list":
        return "On the dock: " + ", ".join(i["label"].title() for i in d.items()) + "."
    elif action == "dock_reset":
        out = d.reset()
    else:
        return f"Unknown action {action}."
    STATE.update(dock=d.items())
    STATE.toast(out.upper()[:60])
    return out
