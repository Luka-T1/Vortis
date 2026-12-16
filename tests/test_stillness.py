import numpy as np

from core.stillness import Stillness


def room(seed=0):
    return np.clip(np.full((360, 640, 3), 90, np.int16) + np.random.default_rng(seed).integers(-12, 13, (360, 640, 3)), 0, 255).astype(np.uint8)


def test_noise_is_still_and_a_hand_is_not():
    s = Stillness(2.0)
    assert s.moved(room(0), 0.0)
    assert not any(s.moved(room(i), i * 0.25) for i in range(1, 7))
    hand = room(8)
    hand[200:260, 300:350] = 190
    assert s.moved(hand, 1.8)


def test_a_still_picture_is_used_again_after_the_refresh_time():
    s = Stillness(2.0)
    s.moved(room(0), 0.0)
    assert not s.moved(room(1), 1.9) and s.moved(room(2), 2.1)


def test_slow_drift_adds_up_to_a_change():
    s = Stillness(60.0)
    s.moved(np.full((360, 640, 3), 90, np.uint8), 0.0)
    assert any(s.moved(np.full((360, 640, 3), 90 + i * 2, np.uint8), i) for i in range(1, 12))
