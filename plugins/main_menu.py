PLUGIN = {
    "name": "main_menu",
    "description": (
        "Customize the MAIN MENU: the radial menu that opens on the HUD (not the holo-desk dock, which "
        "is the hud_panels tool). Use it for 'put weather on the main menu', 'add Notes to my menu', "
        "'make the menu for studying', 'change the main menu to work mode', 'what is on my menu', "
        "'take INVENTOR off the menu', 'move Camera to first place', 'reset the menu'. Actions: "
        "template (morph the whole menu into a named preset: essentials, work, study, media or maker; "
        "give name); templates (list the presets); list (say what is on the menu); add (label, plus "
        "ask for a question or command the assistant should carry out when picked, or url, or app, "
        "or panel; with only a label it adds a known entry such as WEATHER, MUSIC, FOCUS or TV; "
        "optional position, 1 is first); remove (label); move (label, position); set (labels: the "
        "whole menu as a list of known entry names, at most 8); reset (back to the essentials). "
        "The menu holds 8 entries."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["add", "remove", "move", "list", "template", "templates", "set", "reset"]},
            "label": {"type": "STRING", "description": "Name on the menu slice, e.g. WEATHER (12 letters at most)"},
            "name": {"type": "STRING", "description": "Template name: essentials, work, study, media or maker"},
            "ask": {"type": "STRING", "description": "A sentence the assistant carries out when the entry is picked"},
            "url": {"type": "STRING", "description": "Web address the entry opens"},
            "app": {"type": "STRING", "description": "Allowed app the entry starts"},
            "panel": {"type": "STRING", "description": "HUD panel: logger, devices, models, tasks or hands"},
            "position": {"type": "INTEGER", "description": "Place on the menu, 1 is first"},
            "labels": {"type": "ARRAY", "items": {"type": "STRING"},
                       "description": "For set: the entry names, in order"},
        },
        "required": ["action"],
    },
}


def _entry(parameters: dict, label: str) -> tuple:
    from core import home_menu, hud_views

    if parameters.get("ask"):
        return "ask", str(parameters["ask"])
    if parameters.get("url"):
        return "url", str(parameters["url"])
    if parameters.get("app"):
        return "app", str(parameters["app"])
    panel = hud_views.resolve(str(parameters.get("panel") or ""))
    if panel:
        return "panel", panel
    known = home_menu.catalog().get(home_menu.label_of(label))
    return (known["kind"], known["target"]) if known else ("", "")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import home_menu

    action = str(parameters.get("action") or "").lower()
    label = str(parameters.get("label") or "")
    m = home_menu.menu()
    try:
        position = int(parameters["position"]) if parameters.get("position") else None
    except (TypeError, ValueError):
        position = None
    if action == "template":
        return m.apply_template(str(parameters.get("name") or label))
    if action == "templates":
        return "Menu presets: " + "; ".join(f"{n} ({a})" for n, a in m.templates().items())
    if action == "list":
        return "On the main menu: " + ", ".join(i["label"].title() for i in m.items()) + "."
    if action == "add":
        kind, target = _entry(parameters, label)
        if not kind:
            return (f"I do not know {label or 'that'}. Say what it should do: a question for me, "
                    "a web address, an allowed app or a panel.")
        return m.add(label or target, kind, target, position)
    if action == "remove":
        return m.remove(label)
    if action == "move":
        if position is None:
            return "Say which place it should go to."
        return m.move(label, position)
    if action == "set":
        names = parameters.get("labels")
        if isinstance(names, str):
            names = [n for n in names.replace(",", " ").split() if n]
        cat = home_menu.catalog()
        picked, unknown = [], []
        for n in names or []:
            item = cat.get(home_menu.label_of(n))
            (picked if item else unknown).append(item or str(n))
        if unknown:
            return f"I do not know: {', '.join(unknown)}. Known: {', '.join(sorted(cat))}."
        return m.set_items(picked)
    if action == "reset":
        return m.reset()
    return f"Unknown action {action}."
