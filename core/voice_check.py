from __future__ import annotations

import importlib.util
import threading
from collections import deque
from pathlib import Path

import numpy as np

LOUDER = 1.8
ROOM_BLOCKS = 150
ROOM_MIN = 16
ROOM_Q = 90
EDGE = 2
LOUD_BLOCKS = 5
SPEECH = 0.5
FRAME = 512


def rms(pcm) -> float:
    x = np.asarray(pcm, dtype=np.float32)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


class Room:
    def __init__(self):
        self.levels: deque[float] = deque(maxlen=ROOM_BLOCKS)
        self.kept: list[float] = []

    def hear(self, pcm) -> None:
        self.levels.append(rms(pcm))

    def keep(self, run: int) -> None:
        self.kept = list(self.levels)[:-(run + EDGE)]

    def restore(self) -> None:
        self.levels = deque(self.kept, maxlen=ROOM_BLOCKS)

    def stands_out(self, run: int) -> bool:
        levels = list(self.levels)
        before, now = levels[:-(run + EDGE)], levels[-run:]
        if len(before) < ROOM_MIN or not now:
            return False
        return float(np.mean(now)) >= LOUDER * max(1.0, float(np.percentile(before, ROOM_Q)))


class Speech:
    def __init__(self):
        self.session = None

    def load(self) -> bool:
        try:
            import onnxruntime as ort

            spec = importlib.util.find_spec("openwakeword")
            path = Path(spec.origin).parent / "resources" / "models" / "silero_vad.onnx"
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = opts.inter_op_num_threads = 1
            session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
            self._score(session, np.zeros(FRAME, np.float32))
            self.session = session
        except Exception as e:
            print(f"[JARVIS] speech detector unavailable ({e}), loudness alone decides")
        return self.session is not None

    def load_soon(self) -> None:
        threading.Thread(target=self.load, daemon=True, name="speech-detector").start()

    @staticmethod
    def _score(session, x) -> float:
        h, c, best = np.zeros((2, 1, 64), np.float32), np.zeros((2, 1, 64), np.float32), 0.0
        rate = np.array(16000, np.int64)
        for at in range(0, len(x) - FRAME + 1, FRAME):
            out, h, c = session.run(None, {"input": x[None, at:at + FRAME], "sr": rate, "h": h, "c": c})
            best = max(best, float(out[0][0]))
        return best

    def heard(self, blocks) -> bool:
        if self.session is None:
            return True
        try:
            x = np.frombuffer(b"".join(blocks), np.int16).astype(np.float32) / 32768
            return self._score(self.session, x) >= SPEECH
        except Exception:
            return True
