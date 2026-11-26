import numpy as np
import pytest

from core.startup_listener import FRAME, Segmenter, is_startup


@pytest.mark.parametrize("text", [
    "Jarvis startup", "Jarvis, start up.", "jarvis. startup", "Hey Jarvis, startup", "JARVIS START UP!",
])
def test_startup_phrases(text):
    assert is_startup(text)


@pytest.mark.parametrize("text", [
    "", "jarvis what time is it", "start the car", "the car won't start", "good morning",
    "the startup company is great", "turn on the lights", "Startup.", "Travis startup",
    "Gervais start up", "Jarvis start", "Jarvis, please start up", "start up Jarvis",
    "Jarvis startup is what I said to him", "Thank you.", "Jarvis",
])
def test_other_speech_is_ignored(text):
    assert not is_startup(text)


def frames(level, n):
    rng = np.random.default_rng(1)
    return [(rng.standard_normal(FRAME) * level).astype(np.int16) for _ in range(n)]


def test_speech_is_cut_into_one_clip():
    seg = Segmenter()
    out = []
    for f in frames(30, 40) + frames(3000, 40) + frames(30, 40):
        c = seg.feed(f)
        if c is not None:
            out.append(c)
    assert len(out) == 1 and len(out[0]) / 16000 >= 0.9


def test_silence_and_short_clicks_make_no_clip():
    seg = Segmenter()
    got = [seg.feed(f) for f in frames(30, 200) + frames(3000, 4) + frames(30, 60)]
    assert all(g is None for g in got)


def test_long_speech_is_capped():
    seg = Segmenter()
    got = [seg.feed(f) for f in frames(3000, 300)]
    assert any(g is not None for g in got)


def test_looping_transcript_is_dropped():
    from core.startup_listener import looping
    assert looping('I will just say ' * 12) == ''
    assert looping('hey jarvis start up') == 'hey jarvis start up'
