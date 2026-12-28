import asyncio
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from core.sleep_mode import NapVoice

ROOT = Path(__file__).resolve().parent.parent


def test_goodbye_is_heard_once_however_often_the_model_repeats_it():
    v = NapVoice()
    assert not v.sound()
    v.announce()
    assert v.sound()
    v.cut()
    v.turn_over()
    assert v.sound() and v.sound()
    v.turn_over()
    assert not v.sound()
    v.turn_over()
    assert not v.sound()


def test_microphone_sends_nothing_while_falling_asleep(monkeypatch):
    main = pytest.importorskip("main")
    got = {}

    class Mic:
        def __init__(self, **k):
            got["callback"] = k["callback"]

        def __enter__(self):
            raise asyncio.CancelledError

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(main.sd, "InputStream", Mic)
    monkeypatch.setattr(main.file_mic, "folder", lambda: None)
    monkeypatch.setattr(main.inputlock, "held", lambda: False)
    j = MagicMock()
    j._wake_enabled, j._awake, j._is_speaking = False, True, True
    j._echo.is_user_speech.return_value = True
    j._echo.required_blocks = 2
    j._hold.active = False
    j._barge_run, j._barge_pre, j.ui.muted = 0, [], False
    loop = MagicMock()

    async def grab():
        monkeypatch.setattr(main.asyncio, "get_event_loop", lambda: loop)
        try:
            await main.JarvisLive._listen_audio(j)
        except (asyncio.CancelledError, Exception):
            pass

    asyncio.run(grab())
    block = np.full((1024, 1), 9000, dtype=np.int16)
    for napping, sent in ((True, False), (False, True)):
        loop.reset_mock()
        j._napping = napping
        for _ in range(4):
            got["callback"](block, 1024, None, None)
        assert loop.call_soon_threadsafe.called is sent


def test_a_missing_microphone_does_not_end_the_session(monkeypatch):
    main = pytest.importorskip("main")
    tries = []

    class Mic:
        def __init__(self, **k):
            tries.append(k["device"])
            if len(tries) < 9:
                raise OSError("no microphone")

        def __enter__(self):
            raise asyncio.CancelledError

        def __exit__(self, *a):
            return False

    async def no_wait(_s):
        pass

    monkeypatch.setattr(main.sd, "InputStream", Mic)
    monkeypatch.setattr(main.file_mic, "folder", lambda: None)
    monkeypatch.setattr(main.audio_devices, "resolve", lambda *a: None)
    j = MagicMock()

    async def listen():
        monkeypatch.setattr(main.asyncio, "sleep", no_wait)
        with pytest.raises(asyncio.CancelledError):
            await main.JarvisLive._listen_audio(j)

    asyncio.run(listen())
    said = [c.args[0] for c in j.ui.write_log.call_args_list if "No microphone" in c.args[0]]
    assert len(tries) == 9 and len(said) == 1


def test_model_repeating_the_goodbye_is_not_played():
    main = pytest.importorskip("main")
    turn = SimpleNamespace(interrupted=False, turn_complete=True, output_transcription=None, input_transcription=None)

    def reply(data=None, content=None):
        return SimpleNamespace(data=data, server_content=content, tool_call=None, go_away=None,
                               session_resumption_update=None, usage_metadata=None, tool_call_cancellation=None)

    async def go():
        j = MagicMock()
        j._napping, j._interrupted, j._goaway_by = True, False, None
        j._basics.stale = False
        j._voice_turn.sound.return_value = True
        j._voice_turn.complete.return_value = ("", b"", "")
        j._nap_voice = NapVoice()
        j._nap_voice.announce()
        j.audio_in_queue = asyncio.Queue()

        async def receive():
            for _ in range(3):
                yield reply(data=b"\0" * 2400)
                yield reply(content=turn)
            raise asyncio.CancelledError

        j.session.receive = receive
        try:
            await main.JarvisLive._receive_audio(j)
        except asyncio.CancelledError:
            pass
        return j.audio_in_queue.qsize()

    assert asyncio.run(go()) == 1


@pytest.mark.parametrize("hidden", [False, True])
def test_closing_the_window_ends_the_app(hidden):
    code = f"""
        from PyQt6.QtCore import QTimer, Qt
        from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget
        import core.instance
        core.instance.InstanceServer = lambda emit: type("S", (), {{"start": lambda s: False}})()
        from gui.presence import Presence
        app = QApplication([])
        win, other = QMainWindow(), QWidget(None, Qt.WindowType.FramelessWindowHint)
        win.show(); other.show()
        keep = Presence(win)
        if {hidden}:
            win.hide()
        QTimer.singleShot(100, win.close)
        QTimer.singleShot(5000, lambda: app.exit(7))
        raise SystemExit(app.exec())
    """
    import os

    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, timeout=60,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_exit_is_not_held_up_by_a_stuck_handler():
    code = """
        import atexit, time
        import main
        main.EXIT_LIMIT = 1.0
        atexit.register(lambda: time.sleep(60))
        main._exit_process(0)
    """
    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, timeout=45, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_closing_goes_quiet_at_once():
    main = pytest.importorskip("main")
    j = MagicMock()
    j._loop = None
    main.JarvisLive.finish(j)
    assert j._napping is True and not j._nap_voice.sound()
    j.interrupt.assert_called_once()
    j._reports.halt.assert_called_once()
