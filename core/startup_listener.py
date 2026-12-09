from __future__ import annotations

import collections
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
MIN_LEVEL = 350.0
START_FRAMES = 2
PRE_ROLL = 10
END_SILENCE = 0.7
MAX_CLIP = 4.0
MIN_CLIP = 0.5
UNLOAD_AFTER = 900.0
CANDIDATE = 0.02
COMMAND_MAX = 3.2
PORT = 47653

_PHRASE = re.compile(r"^(?:(?:hey|ok|okay) )?jarvis (?:startup|start up)$")


def is_startup(text: str) -> bool:
    low = re.sub(r"[^a-z ]", " ", str(text or "").lower())
    return bool(_PHRASE.match(" ".join(low.split())))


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
                                            vad_filter=True, temperature=0.0)
        kept = [s.text for s in segments if s.no_speech_prob < 0.5 and s.avg_logprob > -1.0]
        return looping(" ".join(kept).strip())

    def idle(self) -> None:
        if self.model is not None and time.monotonic() - self.used > UNLOAD_AFTER:
            self.model = None


def looping(text: str) -> str:
    words = text.lower().split()
    if len(words) >= 12 and len(set(words)) / len(words) < 0.35:
        return ""
    return text


class Launcher:
    def __init__(self, root: Path, cooldown: float = 20.0):
        self.root = root
        self.cooldown = cooldown
        self.last = -cooldown

    def fire(self, why: str) -> bool:
        now = time.monotonic()
        if now - self.last <= self.cooldown or app_running():
            return False
        self.last = now
        print(f"[Listener] {time.strftime('%H:%M:%S')} starting Vortis ({why})")
        acknowledge()
        launch_app(self.root)
        return True


def _mic_loop(callback, blocksize: int, on_open=None) -> None:
    import sounddevice as sd

    while True:
        if app_running():
            time.sleep(3)
            continue
        try:
            if on_open:
                on_open()
            with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=blocksize,
                                callback=callback):
                while not app_running():
                    time.sleep(2)
        except Exception as e:
            print(f"[Listener] microphone: {e}")
            time.sleep(10)


class Hybrid:
    def __init__(self, spotter, launcher: Launcher, candidate: float = CANDIDATE):
        self.spotter = spotter
        self.launcher = launcher
        self.candidate = candidate
        self.seg = Segmenter()
        self.recent: collections.deque = collections.deque(maxlen=int(MAX_CLIP * RATE / FRAME) + PRE_ROLL)

    def reset(self) -> None:
        self.spotter.reset()
        self.seg = Segmenter()
        self.recent.clear()

    def feed(self, frame) -> Optional[np.ndarray]:
        if self.spotter.process(frame):
            print(f"[Listener] {time.strftime('%H:%M:%S')} heard 'Hey Jarvis' (score {self.spotter.peak:.2f})")
            self.reset()
            self.launcher.fire("wake word")
            return None
        self.recent.append(self.spotter.last_score)
        clip = self.seg.feed(frame)
        if clip is None:
            return None
        peak = max(self.recent, default=0.0)
        self.recent.clear()
        if peak < self.candidate or len(clip) / RATE > COMMAND_MAX:
            return None
        print(f"[Listener] {time.strftime('%H:%M:%S')} candidate score {peak:.2f}")
        return clip

    def confirm(self, clip, transcribe) -> bool:
        began = time.monotonic()
        heard = transcribe(clip)
        match = is_startup(heard)
        print(f"[Listener] {time.strftime('%H:%M:%S')} {len(clip) / RATE:.1f}s "
              f"stt {time.monotonic() - began:.1f}s heard {heard!r} match {match}")
        return match and self.launcher.fire("speech recognition")


def run_spotter(root: Path) -> None:
    from core.wake_word import Spotter

    hybrid = Hybrid(Spotter(), Launcher(root))
    frames: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)
    clips: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=2)
    rec = Recognizer()

    def worker():
        while True:
            frame = frames.get()
            try:
                clip = hybrid.feed(frame)
                if clip is not None:
                    clips.put_nowait(clip)
            except queue.Full:
                pass
            except Exception as e:
                print(f"[Listener] {e}")

    def confirmer():
        while True:
            try:
                clip = clips.get(timeout=5)
            except queue.Empty:
                rec.idle()
                continue
            try:
                hybrid.confirm(clip, rec.text)
            except Exception as e:
                print(f"[Listener] {e}")

    threading.Thread(target=worker, daemon=True, name="listener-wake").start()
    threading.Thread(target=confirmer, daemon=True, name="listener-stt").start()

    def callback(indata, n, t, status):
        try:
            frames.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def opened():
        hybrid.reset()
        while not frames.empty():
            try:
                frames.get_nowait()
            except queue.Empty:
                break

    print("[Listener] listening for 'Hey Jarvis' and 'Jarvis startup'")
    _mic_loop(callback, FRAME, opened)


def run(root: Path) -> None:
    try:
        from core import wake_word

        if wake_word.is_ready():
            return run_spotter(root)
    except Exception as e:
        print(f"[Listener] wake word unavailable, using speech recognition: {e}")
    run_whisper(root)


def run_whisper(root: Path) -> None:
    clips: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=4)
    seg = Segmenter()
    rec = Recognizer()
    launcher = Launcher(root)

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
            if is_startup(heard):
                launcher.fire("speech recognition")

    threading.Thread(target=worker, daemon=True, name="listener-stt").start()

    def callback(indata, frames, t, status):
        clip = seg.feed(indata[:, 0].copy())
        if clip is not None:
            try:
                clips.put_nowait(clip)
            except queue.Full:
                pass

    _mic_loop(callback, FRAME)
