import numpy as np
import pytest

from core import wake_word
from core.wake_word import CHUNK, Spotter, Trigger, jarvis_score


def test_trigger_needs_consecutive_frames():
    t = Trigger(threshold=0.5, patience=2, refractory=0.0)
    assert not t.step(0.9)
    assert t.step(0.9)


def test_trigger_single_spike_does_not_fire():
    t = Trigger(threshold=0.5, patience=2, refractory=0.0)
    assert [t.step(s) for s in (0.9, 0.1, 0.9, 0.1)] == [False] * 4


def test_trigger_fires_once_per_utterance():
    t = Trigger(threshold=0.5, patience=2, refractory=0.0)
    assert sum(t.step(0.95) for _ in range(20)) == 1


def test_trigger_refractory_blocks_quick_repeat():
    t = Trigger(threshold=0.5, patience=1, refractory=1.0, chunk_seconds=0.1)
    assert t.step(0.9)
    t.step(0.0)
    assert not t.step(0.9)
    for _ in range(10):
        t.step(0.0)
    assert t.step(0.9)


def test_jarvis_score_ignores_other_models():
    assert jarvis_score({"alexa": 0.99}) == 0.0
    assert jarvis_score({"hey_jarvis_v0.1": 0.7, "alexa": 0.99}) == 0.7
    assert jarvis_score(None) == 0.0


class FakeModel:
    def __init__(self, scores):
        self.scores = list(scores)
        self.frames = []

    def predict(self, frame):
        self.frames.append(len(frame))
        return {"hey_jarvis": self.scores.pop(0) if self.scores else 0.0}

    def reset(self):
        pass


def test_spotter_rechunks_odd_sized_mic_frames():
    model = FakeModel([0.0] * 10)
    sp = Spotter(model=model)
    for _ in range(5):
        sp.process(np.zeros(1024, dtype=np.int16))
    assert model.frames == [CHUNK] * 4
    assert sp.pending.size == 5 * 1024 - 4 * CHUNK


def test_spotter_fires_and_tracks_peak():
    sp = Spotter(model=FakeModel([0.1, 0.8, 0.9, 0.2]), patience=2)
    assert sp.process(np.zeros(4 * CHUNK, dtype=np.int16)) == 1
    assert sp.peak == pytest.approx(0.9)
    sp.reset()
    assert sp.peak == 0.0 and sp.pending.size == 0


wa = pytest.importorskip("wake_audio")


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    if not wake_word.is_ready():
        pytest.skip("openwakeword model not installed")
    if not wa.sapi_available():
        pytest.skip("no Windows speech voices")
    return wa.build(tmp_path_factory.mktemp("wake"))


def _fires(sp, clip, **kw):
    sp.reset()
    return sp.process(wa.place(clip, **kw))


def test_real_model_hears_hey_jarvis(corpus):
    sp = Spotter()
    hits = sum(_fires(sp, c) > 0 for c in corpus["pos"])
    assert hits >= len(corpus["pos"]) - 1
    assert all(_fires(sp, c) <= 1 for c in corpus["pos"])


def test_real_model_ignores_speech_without_the_name(corpus):
    sp = Spotter()
    assert sum(_fires(sp, c) for c in corpus["neg"]) == 0


def test_real_model_ignores_noise_and_silence(corpus):
    sp = Spotter()
    assert sp.process(wa.noise(10 * wa.RATE, 300, 1).astype(np.int16)) == 0
    assert sp.process(np.zeros(10 * wa.RATE, dtype=np.int16)) == 0
