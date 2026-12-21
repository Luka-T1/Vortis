import atexit
import os
import sys
import types

from core import killphrase


def test_voice_exit_unregisters_the_audio_library_exit_handler_first(monkeypatch):
    calls = []
    fake = types.ModuleType("sounddevice")
    fake._exit_handler = object()
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(atexit, "unregister", lambda fn: calls.append(("unregister", fn is fake._exit_handler)))
    monkeypatch.setattr(atexit, "_run_exitfuncs", lambda: calls.append("exitfuncs"))
    monkeypatch.setattr(os, "_exit", lambda code: calls.append(("exit", code)))
    killphrase.exit_now(3)
    assert calls == [("unregister", True), "exitfuncs", ("exit", 3)]
