from core.noise_gate import NoiseGate
from gui import web_hud


def _feed(gate, values, start=0.0, step=0.06):
    return [gate(v, start + i * step) for i, v in enumerate(values)]


def test_steady_noise_is_silence_and_speech_is_not():
    gate = NoiseGate()
    assert not any(_feed(gate, [0.03, 0.05, 0.04, 0.06, 0.035] * 30)[1:])
    speech = [0.3, 0.45, 0.04, 0.5, 0.2] * 40
    shown = _feed(gate, speech, start=9.0)
    assert [s for s, v in zip(shown, speech) if v >= 0.2] == [v for v in speech if v >= 0.2]


def test_loud_constant_sound_is_still_shown():
    assert all(_feed(NoiseGate(), [0.3] * 200))


def test_backdrop_slows_at_rest_and_wakes_on_hand_voice_or_answer(monkeypatch):
    state = {"status": "LISTENING", "level": 0.0}
    monkeypatch.setattr(web_hud, "STATE", type("S", (), {"get": staticmethod(lambda k, d=None: state.get(k, d))}))
    drop = web_hud.Backdrop()
    assert drop._rate(100.0) == web_hud.CAM_REST_FPS
    for wake in ({"pointer": {"on": True}}, {"level": 0.3}, {"status": "SPEAKING"}):
        before = dict(state)
        state.update(wake)
        assert drop._rate(200.0) == web_hud.CAM_FPS
        state.clear()
        state.update(before)
        assert drop._rate(201.0) == web_hud.CAM_FPS
        assert drop._rate(200.0 + web_hud.CAM_AWAKE_S + 1) == web_hud.CAM_REST_FPS
        drop._awake = 0.0
