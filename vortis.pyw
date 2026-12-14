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
    if "restart" in flags:
        return "restart", False
    if {"background", "b", "autostart"} & flags:
        return "background", True
    if "toggle" in flags:
        return "toggle", False
    return "show", False


def _log_to_file() -> None:
    if sys.stdout is None or sys.stderr is None or not sys.stdout.isatty():
        log_dir = Path.home() / ".vortis" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stream = open(log_dir / "vortis.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = stream


def _prewarm() -> None:
    import importlib
    import threading

    def load(name: str) -> None:
        try:
            importlib.import_module(name)
        except Exception:
            pass

    for name in ("google.genai", "sounddevice", "numpy", "PyQt6.QtWebEngineWidgets"):
        threading.Thread(target=load, args=(name,), daemon=True).start()


def run() -> None:
    if any(a.lower().lstrip("-/") == "duet-ping" for a in sys.argv[1:]):
        _log_to_file()
        from core import duet_bridge

        sys.exit(duet_bridge.cli(["duet-ping"]))
    from core.instance import signal_running, wait_until_free

    command, background = _args()
    if command == "restart":
        wait_until_free(30.0)
        command = "show"
    if signal_running(command):
        return
    if command == "quit":
        return
    _log_to_file()
    from core import errlog

    errlog.install()
    _prewarm()
    os.environ["VORTIS_START"] = "background" if background else "show"
    if os.environ.get("VORTIS_PROFILE"):
        from core import sampler

        sampler.start()
    import main

    main.main()


if __name__ == "__main__":
    run()
