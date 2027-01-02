import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))


def _args() -> tuple[str, bool]:
    flags = {a.lower().lstrip("-/") for a in sys.argv[1:]}
    if "quit" in flags:
        return "quit", False
    if "testiraj-osnovno" in flags:
        return "testiraj-osnovno", False
    if "restart" in flags:
        return "restart", False
    if "sleep" in flags:
        return "sleep", False
    if "wake" in flags:
        return "wake", False
    if {"background", "b", "autostart"} & flags:
        return "background", True
    if "toggle" in flags:
        return "toggle", False
    return "show", False


def _log_to_file() -> None:
    from core import runlog

    detached = sys.stdout is None or sys.stderr is None or not sys.stdout.isatty()
    runlog.start(ROOT, redirect=detached)


def _prewarm() -> None:
    import importlib
    import threading

    def load(name: str) -> None:
        try:
            importlib.import_module(name)
        except Exception:
            pass

    for name in ("sounddevice", "numpy", "PyQt6.QtWebEngineWidgets", "google.genai"):
        threading.Thread(target=load, args=(name,), daemon=True).start()


def _keep_listener() -> None:
    try:
        from core import listener_keeper

        state = listener_keeper.ensure(ROOT)
        if state == "started":
            print("[Listener] wake-phrase listener was not running; started it again", flush=True)
    except Exception as e:
        print(f"[Listener] could not check the wake-phrase listener: {e}", flush=True)


def run() -> None:
    if any(a.lower().lstrip("-/") == "duet-ping" for a in sys.argv[1:]):
        _log_to_file()
        from core import duet_bridge

        sys.exit(duet_bridge.cli(["duet-ping"]))
    from core.instance import claim, replace_running, signal_running

    command, background = _args()
    if command == "restart":
        if replace_running() == "stuck":
            return
        command = "show"
    if signal_running(command):
        return
    if command == "quit":
        return
    if command == "testiraj-osnovno":
        sys.exit(3)
    if not claim(command):
        return
    _log_to_file()
    from core import errlog

    errlog.install()
    _keep_listener()
    _prewarm()
    os.environ["VORTIS_START"] = "background" if background else "show"
    if os.environ.get("VORTIS_PROFILE"):
        from core import sampler

        sampler.start()
    import main

    main.main()


if __name__ == "__main__":
    run()
