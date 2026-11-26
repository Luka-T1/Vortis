from __future__ import annotations

import queue
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

RATE = 16000
FRAME = 480
MIN_LEVEL = 200.0
START_FRAMES = 2
PRE_ROLL = 10
END_SILENCE = 0.7
MAX_CLIP = 4.0
MIN_CLIP = 0.5
UNLOAD_AFTER = 86400.0
PORT = 47653

_NAME = r"(?:jarvis|jarvi[sz]e?|jarves|garvis|jarwis|јарвис|гарвис|džarvis|dzarvis)"
_START = r"(?:start ?up|startup|start|boot(?: up)?|wake up|power on|turn on|online|pokreni(?: se)?|startuj|upali(?: se)?|покрени|стартуј|упали)"
_PHRASE = re.compile(rf"{_NAME}\W+(?:\w+\W+){{0,2}}{_START}|{_START}\W+(?:\w+\W+){{0,1}}{_NAME}", re.IGNORECASE)


_STARTERS = {"startup", "start", "boot", "wake", "online", "pokreni", "startuj", "upali", "покрени", "стартуј", "упали"}


def _name_like(token: str) -> bool:
    import difflib

    token = re.sub(r"\W", "", token)
    return len(token) >= 4 and difflib.SequenceMatcher(None, token, "jarvis").ratio() >= 0.6


def is_startup(text: str) -> bool:
    low = " ".join(str(text or "").lower().split())
    if _PHRASE.search(low):
        return True
    words = [re.sub(r"\W", "", w) for w in low.split()]
    words = [w for w in words if w]
    if not words or len(words) > 6:
        return False
    starter = any(w in _STARTERS for w in words) or "start up" in low
    if starter and any(_name_like(w) for w in words):
        return True
    return len(words) <= 3 and starter and ("startup" in words or "start up" in low)


class Segmenter:
    def __init__(self, min_level: float = MIN_LEVEL):
        self.min_level = min_level
        self.floor = min_level / 3
        self.hot = 0
        self.quiet = 0
        self.frames: list = []
        self.active = False
        self.spoken = 0

    def feed(self, frame) -> Optional[np.ndarray]:
        level = float(np.sqrt(np.mean(np.square(frame.astype(np.float32)))))
        loud = level > max(self.floor * 3.0, self.min_level)
        if not self.active:
            if not loud:
                self.floor = 0.97 * self.floor + 0.03 * level
                self.hot = 0
                self.frames = (self.frames + [frame])[-PRE_ROLL:]
                return None
            self.hot += 1
            self.frames.append(frame)
            if self.hot >= START_FRAMES:
                self.active, self.quiet, self.spoken = True, 0, self.hot
            return None
        self.frames.append(frame)
        self.quiet = 0 if loud else self.quiet + 1
        self.spoken += 1 if loud else 0
        seconds = len(self.frames) * FRAME / RATE
        if self.quiet * FRAME / RATE >= END_SILENCE or seconds >= MAX_CLIP:
            clip = np.concatenate(self.frames)
            spoken, self.spoken = self.spoken, 0
            self.active, self.hot, self.quiet, self.frames = False, 0, 0, []
            return clip if spoken * FRAME / RATE >= MIN_CLIP else None
        return None


def app_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.4):
            return True
    except OSError:
        return False


def acknowledge() -> None:
    try:
        import winsound

        winsound.Beep(784, 90)
        winsound.Beep(1175, 140)
    except Exception:
        pass


def launch_app(root: Path) -> None:
    flags = 0x00000008 | 0x00000200
    subprocess.Popen([sys.executable, str(root / "vortis.pyw"), "show"], cwd=str(root),
                     creationflags=flags, close_fds=True)


class Recognizer:
    def __init__(self):
        self.model = None
        self.used = 0.0

    def load(self) -> None:
        if self.model is None:
            from faster_whisper import WhisperModel

            self.model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2)
        self.used = time.monotonic()

    def text(self, clip: np.ndarray) -> str:
        self.load()
        audio = clip.astype(np.float32) / 32768.0
        segments, _ = self.model.transcribe(audio, beam_size=1, language="en", condition_on_previous_text=False,
                                            initial_prompt="Jarvis startup. Jarvis, start up.")
        return " ".join(s.text for s in segments).strip()

    def idle(self) -> None:
        if self.model is not None and time.monotonic() - self.used > UNLOAD_AFTER:
            self.model = None


def run(root: Path) -> None:
    import sounddevice as sd

    clips: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=4)
    seg = Segmenter()
    rec = Recognizer()
    state = {"launched": 0.0}

    def worker():
        try:
            rec.load()
        except Exception as e:
            print(f"[Listener] model: {e}")
        while True:
            try:
                clip = clips.get(timeout=5)
            except queue.Empty:
                rec.idle()
                continue
            try:
                began = time.monotonic()
                heard = rec.text(clip)
            except Exception as e:
                print(f"[Listener] {e}")
                continue
            level = float(np.sqrt(np.mean(np.square(clip.astype(np.float32)))))
            print(f"[Listener] {time.strftime('%H:%M:%S')} {len(clip) / RATE:.1f}s level {level:.0f} "
                  f"stt {time.monotonic() - began:.1f}s heard {heard!r} match {is_startup(heard)}")
            if is_startup(heard) and time.monotonic() - state["launched"] > 20 and not app_running():
                state["launched"] = time.monotonic()
                acknowledge()
                launch_app(root)

    threading.Thread(target=worker, daemon=True, name="listener-stt").start()

    def callback(indata, frames, t, status):
        clip = seg.feed(indata[:, 0].copy())
        if clip is not None:
            try:
                clips.put_nowait(clip)
            except queue.Full:
                pass

    while True:
        if app_running():
            time.sleep(3)
            continue
        try:
            with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, callback=callback):
                while not app_running():
                    time.sleep(2)
        except Exception as e:
            print(f"[Listener] microphone: {e}")
            time.sleep(10)
