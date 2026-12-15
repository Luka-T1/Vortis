import time
import wave

import numpy as np

from core import file_mic


def test_off_without_the_variable(monkeypatch):
    monkeypatch.delenv(file_mic.ENV, raising=False)
    assert file_mic.folder() is None


def test_file_is_fed_whole_and_once(tmp_path):
    data = np.arange(1000, 4000, dtype=np.int16)
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(data.tobytes())
    heard = []
    with file_mic.FileMic(tmp_path, lambda b, *_: heard.append(b[:, 0].copy()), 16000, 512):
        time.sleep(0.6)
    loud = np.concatenate(heard)
    assert np.array_equal(loud[loud >= 1000], data)
    assert (tmp_path / "a.done").exists()
