"""Talking over the assistant: a voice interrupts at any echo strength, the echo alone never does."""
import numpy as np
import pytest

from core.echo import EchoGuard

RATE, BLOCK = 16000, 1024


def voice(seconds, pitch, seed):
    """Speech-like sound: harmonics of a moving pitch under formants that change five times a second."""
    rng = np.random.default_rng(seed)
    n = int(RATE * seconds)
    t = np.arange(n) / RATE
    phase = 2 * np.pi * np.cumsum(pitch * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * t))) / RATE
    out = np.zeros(n)
    seg = RATE // 5
    for s in range(0, n, seg):
        centres = rng.uniform([300, 900, 2200], [800, 2200, 3400])
        part = slice(s, min(n, s + seg))
        for k in range(1, int(3800 / pitch)):
            amp = sum(np.exp(-((k * pitch - c) / 220) ** 2) for c in centres) + 0.02
            out[part] += amp * np.sin(k * phase[part])
    return out / np.abs(out).max() * 11000


def level(x):
    return min(1.0, float(np.sqrt(np.mean(np.square(x.astype(float))))) / 6000)


def longest_run(gain, user_at=None):
    ours = voice(14, 120, 1)
    mic = np.roll(ours, 3200) * gain + np.random.default_rng(0).normal(0, 12, len(ours))
    if user_at:
        theirs = voice(1.2, 210, 2)
        at = int(user_at * RATE)
        mic[at:at + len(theirs)] += theirs
    guard, run, best = EchoGuard(), 0, 0
    for b in range(0, len(ours) - BLOCK, BLOCK):
        t = b / RATE
        out, heard = ours[b:b + BLOCK].astype(np.int16), np.clip(mic[b:b + BLOCK], -32768, 32767).astype(np.int16)
        guard.note_output(out, RATE, level(out), t)
        run = run + 1 if guard.is_user_speech(heard, RATE, level(heard), t) else 0
        best = max(best, run)
    return best, guard.required_blocks


@pytest.mark.parametrize("gain", [0.0, 0.05, 0.2, 0.5])
def test_voice_over_our_own_speech_interrupts(gain):
    best, needed = longest_run(gain, user_at=8)
    assert best >= needed


@pytest.mark.parametrize("gain", [0.0, 0.05, 0.2, 0.5, 1.0])
def test_echo_alone_does_not(gain):
    best, needed = longest_run(gain)
    assert best < needed


def test_microphone_blocks_arrive_as_a_column():
    """sounddevice hands over (n, 1). That shape once failed quietly, so nobody could ever interrupt."""
    from core.echo import band_energies

    block = voice(0.1, 200, 3)[:BLOCK].astype(np.int16)
    assert np.allclose(band_energies(block.reshape(-1, 1), RATE), band_energies(block, RATE))
