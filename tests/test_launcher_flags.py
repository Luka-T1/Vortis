import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _launcher():
    loader = SourceFileLoader("vortis_launcher", str(ROOT / "vortis.pyw"))
    spec = importlib.util.spec_from_loader("vortis_launcher", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_sleep_and_wake_reach_the_running_copy(monkeypatch):
    mod = _launcher()
    for flag, cmd in (("--sleep", "sleep"), ("--wake", "wake"), ("--quit", "quit"), ("", "show")):
        monkeypatch.setattr(sys, "argv", ["vortis.pyw"] + ([flag] if flag else []))
        assert mod._args()[0] == cmd
