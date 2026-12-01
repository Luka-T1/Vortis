import numpy as np

from core import startup_listener as sl


class FakeSpotter:
    def __init__(self, scores, fire_at=None):
        self.scores = list(scores)
        self.fire_at = fire_at
        self.n = 0
        self.last_score = 0.0
        self.peak = 0.0

    def process(self, frame):
        self.last_score = self.scores[self.n] if self.n < len(self.scores) else 0.0
        self.peak = max(self.peak, self.last_score)
        self.n += 1
        return 1 if self.fire_at is not None and self.n == self.fire_at else 0

    def reset(self):
        self.peak = 0.0


class FakeLauncher:
    def __init__(self):
        self.why = []

    def fire(self, why):
        self.why.append(why)
        return True


def _speech(seconds=1.5):
    quiet = [np.zeros(sl.FRAME, np.int16)] * 20
    loud = [np.full(sl.FRAME, 3000, np.int16)] * int(seconds * sl.RATE / sl.FRAME)
    return quiet + loud + [np.zeros(sl.FRAME, np.int16)] * 40


def _run(hybrid, frames):
    return [c for c in (hybrid.feed(f) for f in frames) if c is not None]


def test_wake_word_starts_at_once():
    la = FakeLauncher()
    frames = _speech()
    h = sl.Hybrid(FakeSpotter([0.0] * len(frames), fire_at=30), la)
    assert _run(h, frames) == []
    assert la.why == ["wake word"]


def test_faint_jarvis_is_sent_for_confirmation():
    frames = _speech()
    scores = [0.0] * len(frames)
    scores[35] = 0.05
    h = sl.Hybrid(FakeSpotter(scores), FakeLauncher())
    assert len(_run(h, frames)) == 1


def test_speech_without_jarvis_is_not_transcribed():
    frames = _speech()
    h = sl.Hybrid(FakeSpotter([0.0] * len(frames)), FakeLauncher())
    assert _run(h, frames) == []


def test_confirmation_fires_only_on_the_phrase():
    la = FakeLauncher()
    h = sl.Hybrid(FakeSpotter([]), la)
    clip = np.zeros(sl.RATE, np.int16)
    assert not h.confirm(clip, lambda c: "Jars and bottles")
    assert h.confirm(clip, lambda c: "Jarvis, start up.")
    assert la.why == ["speech recognition"]


def test_long_running_speech_is_not_transcribed():
    frames = _speech(seconds=5)
    scores = [0.0] * len(frames)
    scores[40] = 0.5
    h = sl.Hybrid(FakeSpotter(scores), FakeLauncher())
    assert _run(h, frames) == []
