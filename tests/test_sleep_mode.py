import time

import numpy as np
import pytest

from core import power, sleep_mode, voicecmd


@pytest.mark.parametrize("text", ["Vortis, wake up!", "Jarvis wake up", "Probudi se.", "Vortis, probudi se", "Hey Jarvis", "Vortex wake up",
                                  "Wake up, Vortis"])
def test_wake_phrases(text):
    assert sleep_mode.is_wake(text)


@pytest.mark.parametrize("text", ["", "wake up", "I wake up at seven", "Vortis", "probudi se u sedam", "Vortis, koliko je sati", "jarvis sleep"])
def test_other_speech_does_not_wake(text):
    assert not sleep_mode.is_wake(text)


@pytest.mark.parametrize("text", ["Vortis sleep", "Jarvis sleep", "Vortis, sleep.", "Vortis, idi na spavanje", "Vortis sleep mode"])
def test_sleep_commands(text):
    assert voicecmd.parse(text) == power.SLEEP


def _say(ear, seconds=1.0):
    t = np.arange(int(16000 * seconds))
    sound = (np.sin(t / 8) * 6000).astype(np.int16)
    for part in (sound, np.zeros(16000, np.int16)):
        for i in range(0, len(part), 1024):
            ear.feed(part[i:i + 1024].reshape(-1, 1))


def _until(check):
    end = time.monotonic() + 3
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    return check()


def test_ear_wakes_once_and_only_on_the_phrase():
    woke, texts = [], iter([["zdravo svima"], ["Vortis wake up"], ["Vortis wake up"]])
    seen = []
    ear = sleep_mode.Ear(lambda: woke.append(1), transcribe=lambda c: seen.append(1) or next(texts))
    _say(ear)
    assert _until(lambda: len(seen) == 1) and not woke
    _say(ear)
    assert _until(lambda: woke)
    _say(ear)
    time.sleep(0.2)
    assert woke == [1]


def test_silence_and_long_speech_are_never_transcribed():
    seen = []
    ear = sleep_mode.Ear(lambda: None, transcribe=lambda c: seen.append(1) or [""])
    ear.feed(np.zeros(16000 * 3, np.int16))
    _say(ear, 6.0)
    time.sleep(0.3)
    ear.close()
    assert len(seen) <= 1


def test_settings_fall_back_on_bad_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sleep_mode, "PATH", tmp_path / "s.json")
    assert sleep_mode.settings() == sleep_mode.DEFAULTS
    (tmp_path / "s.json").write_text('{"auto_minutes": "x", "deep": 1}')
    assert sleep_mode.settings() == sleep_mode.DEFAULTS
    (tmp_path / "s.json").write_text('{"auto_minutes": 3, "deep": true}')
    assert sleep_mode.settings() == {"auto_minutes": 3, "deep": True}


def test_the_cheap_first_pass_lets_only_phrase_like_clips_through():
    cue = lambda t: bool(sleep_mode._CUE.search(sleep_mode._flat(t)))
    for heard in ("Wartis wake up", "Vortis vake up.", "vrtiš, slip", "probudi se", "budi se", "Jarvis"):
        assert cue(heard), heard
    for heard in ("Koliko je sati?", "Which is the main city of France?", "Preskoči na vesti", "Press the key"):
        assert not cue(heard), heard
