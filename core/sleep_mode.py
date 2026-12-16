"""Real sleep: camera, Live session, HUD and models off; only a local ear for the wake phrase.

Light sleep keeps one microphone stream. Sound is cut into short clips in memory, a clip is transcribed
on this PC and dropped. Nothing is written or sent. Deep sleep has no microphone at all: the tray icon
or the shortcut wakes it."""
from __future__ import annotations

import gc
import json
import queue
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np

PATH = Path.home() / ".vortis" / "sleep.json"
DEFAULTS = {"auto_minutes": 10, "deep": False}
RATE, FRAME = 16000, 480
LONGEST = 3.2
AWAKE = threading.Event()      # cleared during sleep; screen-only background loops wait on it
AWAKE.set()
UNLOAD_AFTER = 60.0
_NAME = r"(?:v[oe]rt\w*|w[oe]rt\w*|fort[iy]\w*|jarvis\w*|dzarvis\w*)"
_WAKE = re.compile(rf"^(?:(?:hey|hej|ok|okay) )?(?:{_NAME} (?:wake up|wakeup|probudi se|budi se|ustani)|(?:wake up|probudi se) {_NAME}"
                   rf"|probudi se|(?:hey|hej) {_NAME})$")


def settings() -> dict:
    try:
        got = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = {}
    out = dict(DEFAULTS)
    if isinstance(got, dict):
        if isinstance(got.get("auto_minutes"), (int, float)) and got["auto_minutes"] >= 0:
            out["auto_minutes"] = got["auto_minutes"]
        out["deep"] = got.get("deep") is True
    return out


def is_wake(text: str) -> bool:
    from core.duet_results import fold

    flat = " ".join(re.sub(r"[^a-z0-9 ]+", " ", fold(text)).split())
    return bool(_WAKE.match(flat))


class NapVoice:
    """What may still be heard while falling asleep: the goodbye, once."""

    def __init__(self):
        self._open = self._heard = False

    def announce(self) -> None:
        self._open, self._heard = True, False

    def sound(self) -> bool:
        self._heard = self._heard or self._open
        return self._open

    def cut(self) -> None:
        """The server dropped an older answer; the goodbye is still to come."""
        self._heard = False

    def turn_over(self) -> None:
        if self._heard:
            self._open = False


class Ear:
    """Feeds microphone blocks to the clip cutter; only clips that could be the phrase are transcribed."""

    def __init__(self, on_wake, transcribe=None):
        from core.startup_listener import Segmenter

        self.on_wake = on_wake
        self._cut = Segmenter()
        self._rest = np.empty(0, dtype=np.int16)
        self._clips: queue.Queue = queue.Queue(maxsize=3)
        self._model = None
        self._transcribe = transcribe or self._whisper
        self._stop = threading.Event()
        threading.Thread(target=self._work, daemon=True, name="sleep-ear").start()

    def feed(self, block, *_):
        self._rest = np.concatenate([self._rest, np.asarray(block).reshape(-1)])
        while len(self._rest) >= FRAME:
            frame, self._rest = self._rest[:FRAME].copy(), self._rest[FRAME:]
            clip = self._cut.feed(frame)
            if clip is not None and len(clip) / RATE <= LONGEST:
                try:
                    self._clips.put_nowait(clip)
                except queue.Full:
                    pass

    def close(self) -> None:
        self._stop.set()

    def _whisper(self, clip) -> list[str]:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2)
        audio = clip.astype(np.float32) / 32768.0
        out = []
        for language in ("en", "sr"):
            parts, _ = self._model.transcribe(audio, beam_size=1, language=language, temperature=0.0,
                                              condition_on_previous_text=False, vad_filter=True)
            out.append(" ".join(p.text for p in parts if p.no_speech_prob < 0.5).strip())
            if is_wake(out[-1]):
                break
        return out

    def _work(self) -> None:
        used = time.monotonic()
        while not self._stop.is_set():
            try:
                clip = self._clips.get(timeout=1.0)
            except queue.Empty:
                if self._model is not None and time.monotonic() - used > UNLOAD_AFTER:
                    self._model = None
                    trim()
                continue
            try:
                heard = self._transcribe(clip)
            except Exception as e:
                print(f"[Sleep] ear: {type(e).__name__}")
                continue
            used = time.monotonic()
            if any(is_wake(t) for t in heard) and not self._stop.is_set():
                self._stop.set()
                self.on_wake()
        self._model = None


def trim() -> None:
    gc.collect()
    if sys.platform == "win32":
        try:
            import ctypes

            kernel = ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetProcessWorkingSetSize(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        except Exception:
            pass


def unload_local_model() -> None:
    """Asks Ollama to drop the models it holds. Does nothing when it is not running."""
    import urllib.request

    base = "http://127.0.0.1:11434"
    try:
        with urllib.request.urlopen(base + "/api/ps", timeout=1.5) as r:
            loaded = [m.get("name") for m in json.loads(r.read()).get("models") or []]
        for name in filter(None, loaded):
            body = json.dumps({"model": name, "keep_alive": 0}).encode()
            urllib.request.urlopen(urllib.request.Request(base + "/api/generate", body, {"Content-Type": "application/json"}), timeout=3).close()
    except Exception:
        pass
