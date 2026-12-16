"""Plays WAV files into the microphone callback, for voice tests without a person in the room.

Only used when VORTIS_MIC_DIR is set. The real microphone is then not opened at all. Every file
(16 kHz, mono, 16 bit) dropped into the folder is fed in real time, one after another, then renamed to .done."""
from __future__ import annotations

import json
import os
import threading
import time
import wave
from pathlib import Path

import numpy as np

ENV = "VORTIS_MIC_DIR"


def folder() -> Path | None:
    raw = os.environ.get(ENV, "").strip()
    return Path(raw) if raw and Path(raw).is_dir() else None


class FileMic:
    def __init__(self, where: Path, callback, rate: int, block: int):
        self.where, self.callback, self.rate, self.block = where, callback, rate, block
        self._stop = threading.Event()
        self._rng = np.random.default_rng(1)

    def __enter__(self):
        threading.Thread(target=self._run, daemon=True, name="file-mic").start()
        return self

    def __exit__(self, *_):
        self._stop.set()

    def _load(self):
        for path in sorted(self.where.glob("*.wav")):
            with wave.open(str(path)) as w:
                ok = (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (self.rate, 1, 2)
                data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16) if ok else None
            path.replace(path.with_suffix(".done" if ok else ".bad"))
            if ok:
                return path.stem, data
        return None, None

    def _note(self, **row) -> None:
        with open(self.where / "fed.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), **row}) + "\n")

    def _run(self) -> None:
        name, data, pos = None, None, 0
        due = time.monotonic()
        while not self._stop.is_set():
            if data is None:
                name, data = self._load()
                pos = 0
                if data is not None:
                    self._note(name=name, event="start")
            out = self._rng.integers(-20, 21, self.block).astype(np.int16)
            if data is not None:
                part = data[pos:pos + self.block]
                out[:len(part)] = part
                pos += self.block
                if pos >= len(data):
                    data = None
                    self._note(name=name, event="end")
            self.callback(out.reshape(-1, 1), self.block, None, None)
            due += self.block / self.rate
            time.sleep(max(0.0, due - time.monotonic()))
