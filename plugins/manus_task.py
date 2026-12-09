import threading

from core import manus, specialists

PLUGIN = {
    "name": "manus_task",
    "description": (
        "Hand a long autonomous job to Manus, a cloud agent with its own browser and terminal: wide web "
        "research, comparing many sources, building a report or a small app, anything that takes many "
        "minutes of browsing and work. It returns at once and works in the background; tell the user "
        "in a few words that Manus is on it. The result is shown on screen and you will be asked to "
        "say it. Do not use it for quick questions, calculations or anything on this computer. "
        "mode=cancel stops the running Manus job."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "The whole job with every detail, goal and format the user gave"},
            "profile": {"type": "STRING", "description": "lite, standard (default) or max"},
            "mode": {"type": "STRING", "description": "run (default) or cancel"},
        },
        "required": [],
    },
}

_cancel: dict[int, threading.Event] = {}
_lock = threading.Lock()


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(f"SYS: {text}")
        except Exception:
            pass


def _work(task: str, profile: str, player, stop: threading.Event) -> None:
    def event(kind: str, text: str) -> None:
        _log(player, f"Manus {'started: ' + text if kind == 'started' else text}")

    try:
        result = manus.Manus(profile=profile).run(task, on_event=event, cancel=stop)
    except Exception as e:
        _log(player, f"Manus failed: {e}")
        if not stop.is_set():
            specialists.say(player, f"The Manus job could not finish ({e}). Tell the user briefly.")
        return
    finally:
        with _lock:
            _cancel.pop(id(stop), None)
    text = result["text"] or "Manus finished without a written report."
    if result.get("url"):
        text += f"\n\nFull run: {result['url']}"
    specialists.present(player, "Manus", task, text if "\n---" in text else f"{text[:400]}\n---\n{text}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    mode = str(parameters.get("mode") or "run").strip().lower()
    if mode == "cancel":
        with _lock:
            events = list(_cancel.values())
        for ev in events:
            ev.set()
        return "Stopped the Manus job." if events else "No Manus job is running."
    task = str(parameters.get("task") or "").strip()
    if not task:
        return "I need the job first."
    if not manus.config()["api_key"]:
        return "Manus is not set up: the MANUS_API_KEY line is missing in ~/.vortis/cloud-keys.env. Tell the user."
    stop = threading.Event()
    with _lock:
        _cancel[id(stop)] = stop
    threading.Thread(target=_work, args=(task, str(parameters.get("profile") or ""), player, stop),
                     daemon=True, name="manus").start()
    return "Manus has the job and works in the cloud. Tell the user in a few words that it is on it."
