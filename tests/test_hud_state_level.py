from core.hud_state import HudState


def test_silence_does_not_bump_the_version_every_call():
    s = HudState()
    s.level(0.0)
    v = s.version()
    for _ in range(50):
        s.level(0.0)
        s.level(0.005)
    assert s.version() == v


def test_speech_level_still_bumps_the_version():
    s = HudState()
    v = s.version()
    s.level(0.4)
    assert s.version() == v + 1
    s.level(0.6)
    assert s.version() == v + 2
    s.level(0.0)
    assert s.version() == v + 3
