import io
import logging
import sys
import threading

from core import errlog
from core.errlog import ErrorLog, looks_like_error


def test_classifies_lines():
    assert looks_like_error("[HUD] mirror: Connection refused")
    assert looks_like_error("ValueError: bad value")
    assert looks_like_error("Wake word setup failed: no model")
    assert not looks_like_error("Traceback (most recent call last):")
    assert not looks_like_error('  File "main.py", line 3')
    assert not looks_like_error("[Gestures] open_palm -> stop")
    assert not looks_like_error("Wake word ready.")


def test_tag_becomes_source_and_repeats_collapse():
    log = ErrorLog()
    log.add("[TV] adb refused")
    log.add("[TV] adb refused")
    log.add("disk full", "Files")
    rows = log.rows()
    assert [r[1] for r in rows] == ["TV", "FILES"]
    assert rows[0][2] == "adb refused" and rows[0][3] == 2


def test_install_catches_print_logging_and_threads(monkeypatch):
    log = ErrorLog()
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    monkeypatch.setattr(sys, "stderr", buf)
    monkeypatch.setattr(errlog, "_installed", [False])
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        errlog.install(log)
        assert sys.stderr is sys.stdout
        print("[Mic] open failed: busy")
        print("all good")
        logging.getLogger("core.tts").error("voice timed out")
        t = threading.Thread(target=lambda: 1 / 0, name="worker")
        t.start()
        t.join()
    finally:
        root.handlers[:] = before
    texts = [(r[1], r[2]) for r in log.rows()]
    assert ("MIC", "open failed: busy") in texts
    assert ("TTS", "voice timed out") in texts
    assert ("WORKER", "ZeroDivisionError: division by zero") in texts
    assert all("all good" not in t for _, t in texts)
    assert "all good" in buf.getvalue()
