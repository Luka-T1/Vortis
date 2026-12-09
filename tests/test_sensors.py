import pytest

from core import sensors, voicecmd


@pytest.fixture(autouse=True)
def clean():
    sensors.reset()
    yield
    sensors.reset()


def test_start_stop_and_listing():
    seen = []
    sensors.subscribe(lambda: seen.append(sensors.listing()))
    sensors.start("gestures", "camera")
    sensors.start("operator", "screen")
    sensors.start("bogus", "smell")
    assert sensors.active() == {"camera": ["gestures"], "screen": ["operator"]}
    assert sensors.listing() == [["camera", "gestures"], ["screen", "operator"]]
    sensors.stop("gestures")
    assert sensors.active() == {"screen": ["operator"]}
    assert len(seen) == 3


def test_stop_all_asks_each_and_mutes_mic():
    asked, muted = [], []
    sensors.on_stop_all(lambda: muted.append(True))
    sensors.start("face lock", "camera", stop=lambda: (asked.append("face"), sensors.stop("face lock")))
    sensors.start("hud mirror", "screen")          # no stop: it is only shown, so it goes
    keys = sensors.stop_all()
    assert sorted(keys) == ["face lock", "hud mirror"]
    assert asked == ["face"] and muted == [True]
    assert sensors.active() == {}


def test_stop_kind_only_that_kind():
    sensors.start("backdrop", "camera")
    sensors.start("operator", "screen")
    assert sensors.stop_kind("camera") == ["backdrop"]
    assert sensors.active() == {"screen": ["operator"]}


def test_failing_stop_still_removes():
    def boom():
        raise RuntimeError("x")
    sensors.start("cam", "camera", stop=boom)
    sensors.stop_all(mic=False)
    assert sensors.active() == {}


def test_voice_stop_all_phrase():
    assert voicecmd.parse("jarvis stop all") == voicecmd.STOP_ALL
    assert voicecmd.parse("jarvis, stop everything please") == voicecmd.STOP_ALL
    assert voicecmd.parse("stop all") is None


def test_plugin_stop_all(monkeypatch):
    import plugins.sensors as plug
    muted = []
    sensors.on_stop_all(lambda: muted.append(1))
    sensors.start("camera stream", "camera")
    out = plug.run({"action": "stop_all"})
    assert "camera stream" in out and muted == [1]
    assert plug.run({"action": "list"}).startswith("Nothing")
