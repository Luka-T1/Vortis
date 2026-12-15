from __future__ import annotations

import threading
from importlib.util import find_spec
from pathlib import Path

VOICE = Path.home() / ".vortis" / "voices" / "sr_RS-serbski_institut-medium.onnx"
SLICE = 2400

_lock = threading.Lock()
_voice: list = []


def available() -> bool:
    return find_spec("piper") is not None and VOICE.exists()


def pcm(text: str) -> bytes:
    from piper import PiperVoice

    from providers import audio

    with _lock:
        if not _voice:
            _voice.append(PiperVoice.load(VOICE))
        raw = b"".join(chunk.audio_int16_bytes for chunk in _voice[0].synthesize(text))
        rate = int(getattr(_voice[0].config, "sample_rate", 22050))
    return audio.resample(raw, rate, audio.SPEAKER_RATE)


def slices(data: bytes) -> list[bytes]:
    return [data[i:i + SLICE] for i in range(0, len(data), SLICE)]


def play(text: str, loop, queue, done) -> bool:
    try:
        pieces = slices(pcm(text))
    except Exception as e:
        print(f"[Basics] local voice: {type(e).__name__}: {e}")
        return False

    def put() -> None:
        if done is not None:
            done.clear()
        for piece in pieces:
            queue.put_nowait(piece)
        if done is not None:
            done.set()

    loop.call_soon_threadsafe(put)
    return bool(pieces)


def play_direct(text: str) -> bool:
    try:
        import numpy as np
        import sounddevice as sd

        from providers import audio

        sd.play(np.frombuffer(pcm(text), dtype=np.int16), audio.SPEAKER_RATE)
        return True
    except Exception as e:
        print(f"[Basics] local voice: {type(e).__name__}: {e}")
        return False
