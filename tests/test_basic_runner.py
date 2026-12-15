import asyncio
import sys
import threading
import time

from types import SimpleNamespace

from core import dryrun
from core.basictest import card, runner
from core.basictest.questions import ACT, TALK, Question


class FakeUI:
    def __init__(self):
        self.muted = False
        self.lines = []

    def set_muted(self, value, note=""):
        self.muted = value

    def write_log(self, text):
        self.lines.append(text)


class FakeJarvis:
    _asst_name = "Vortis"

    def __init__(self):
        self.ui = FakeUI()
        self._loop = self.session = object()
        self.audio_in_queue = SimpleNamespace(put_nowait=lambda item: self.heard.append(item), name="real")
        self.heard = []
        self._session_log = ["User: pre"]
        self._wake_enabled, self._awake, self._last_reply_at = False, True, 0.0
        self.opened = []

    async def _run_tool_call(self, fc):
        self.opened.append(fc.name)
        return SimpleNamespace(response={"result": "ok"})

    def _on_text_command(self, text):
        def work():
            if "otvori" in text:
                asyncio.run(self._run_tool_call(SimpleNamespace(id="1", name="open_app", args={"app_name": "Notepad"})))
            if text == "ćuti":
                return
            self.audio_in_queue.put_nowait(b"zvuk")
            self._session_log.append("User: " + text)
            self.ui.write_log("Vortis: Nema na čemu, ser.")

        threading.Thread(target=work).start()


def _run(monkeypatch, tmp_path, questions):
    monkeypatch.setattr(runner, "REPORTS", tmp_path)
    monkeypatch.setattr(runner, "QUIET_S", 0.1)
    monkeypatch.setattr(runner, "PACE_S", 0.0)
    monkeypatch.setattr(runner, "CAP_S", 0.6)
    monkeypatch.setattr(runner, "SETTLE_S", 0.3)
    module = sys.modules[FakeJarvis.__module__]
    monkeypatch.setattr(module, "types", SimpleNamespace(FunctionResponse=lambda **k: SimpleNamespace(**k)), raising=False)
    monkeypatch.setattr(module, "_recall_add", lambda *a: None, raising=False)
    monkeypatch.setattr(runner.Session, "settle", lambda self, quiet, limit: time.sleep(0.15))
    jarvis = FakeJarvis()
    return jarvis, runner.run_live(jarvis, questions)


def test_a_live_run_answers_mutes_and_records_actions(monkeypatch, tmp_path):
    rows = (Question("a", "opšte", "hvala", "spoken", TALK),
            Question("b", "otvori", "otvori Notepad", "would_open", ACT, {"names": ["notepad"]}),
            Question("c", "opšte", "ćuti", "spoken", TALK))
    jarvis, report = _run(monkeypatch, tmp_path, rows)
    assert [r["verdict"] for r in report["rows"]] == ["ok", "ok", "tišina"]
    assert jarvis.opened == [] and jarvis.heard == []
    assert report["rows"][1]["would_do"] == ["open_app(app_name=Notepad)"]
    assert "nisu izvršene" in report["dry_run"]


def test_everything_is_put_back_after_a_run(monkeypatch, tmp_path):
    jarvis, _ = _run(monkeypatch, tmp_path, (Question("a", "opšte", "hvala", "spoken", TALK),))
    assert jarvis._session_log == ["User: pre"]
    assert not jarvis.ui.muted and not dryrun.active()
    assert "_run_tool_call" not in vars(jarvis) and "write_log" not in vars(jarvis.ui)
    assert not getattr(jarvis, "_test_running", False)


def test_face_lock_stops_the_run(monkeypatch, tmp_path):
    from core import inputlock

    monkeypatch.setattr(inputlock, "held", lambda: True)
    shown = []
    assert "Pokrećem" in runner.start(FakeJarvis(), lambda text, report: shown.append((text, report)))
    for _ in range(50):
        if shown:
            break
        time.sleep(0.05)
    assert "Face Lock" in shown[0][0] and shown[0][1] is None


def test_card_lists_failures_without_raw_markup():
    report = {"table": [{"group": "vreme", "ok": 0, "count": 1, "median_ms": 1500, "max_ms": None}],
              "rows": [{"ok": False, "text": "<b>koliko</b>", "verdict": "tišina", "why": "nema odgovora"}]}
    out = card.build("Osnovni test", report)
    assert "1,5 s" in out and "&lt;b&gt;" in out and "<b>koliko" not in out
