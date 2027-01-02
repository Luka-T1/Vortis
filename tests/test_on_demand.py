import threading
import time

import pytest

from core import gesture_modes as gm
from core import gesture_service as gs
from core import installed_apps, optimizer, wake_word
from core.hud_state import STATE
from providers import llm_claude_account as acc


@pytest.fixture
def asked(monkeypatch):
    seen = []
    monkeypatch.setattr(gm, "_hands", None)
    gm.on_hands(seen.append)
    yield seen


def test_the_hand_camera_starts_when_gestures_are_used(asked):
    from core import hud_views
    from plugins import gesture_mode

    gesture_mode.run({"mode": "desktop"})
    gesture_mode.run({"power": "on"})
    hud_views.holo_desk(True)
    assert asked == [True, True, True]
    hud_views.holo_desk(False)
    assert gesture_mode.run({"power": "off"}) == "Hand gestures are off."
    assert asked == [True, True, True, False]
    gm.set_mode("auto")


def test_without_a_camera_service_it_says_so(monkeypatch):
    from plugins import gesture_mode

    monkeypatch.setattr(gm, "_hands", None)
    assert "not available" in gesture_mode.run({"power": "on"})


def service(monkeypatch, runs):
    svc = gs.GestureService(lambda a, g: None, log=lambda m: None)

    def run():
        runs.append("on")
        svc_stop = svc._stop
        svc_stop.wait(5)
        runs.append("off")

    monkeypatch.setattr(svc, "_run", run)
    return svc


def wait_for(fn):
    end = time.monotonic() + 5
    while not fn() and time.monotonic() < end:
        time.sleep(0.01)
    return fn()


def test_the_service_can_be_switched_off_and_straight_on_again(monkeypatch):
    runs = []
    svc = service(monkeypatch, runs)
    assert not svc.running
    svc.want()
    svc.want()
    assert wait_for(lambda: runs == ["on"]) and svc.running
    svc.want(False)
    assert not svc.running
    svc.want()
    assert wait_for(lambda: runs == ["on", "off", "on"]) and svc.running
    svc.stop()
    assert wait_for(lambda: len(runs) == 4)


@pytest.mark.parametrize("always", [False, True])
def test_the_hand_camera_goes_off_by_itself(monkeypatch, always):
    pytest.importorskip("cv2")
    svc = gs.GestureService(lambda a, g: None, log=lambda m: None)
    svc.always = always

    class Nothing:
        def close(self):
            pass

    dropped = []
    monkeypatch.setattr(svc, "_recognizer", Nothing)
    monkeypatch.setattr(gs, "OFF_AFTER", 0.05)
    monkeypatch.setattr(gs.webcam, "need", lambda *a: None)
    monkeypatch.setattr(gs.webcam, "drop", dropped.append)
    monkeypatch.setattr(gs.webcam, "error", lambda: "")
    monkeypatch.setattr(gs.webcam, "latest", lambda seq, wait: (time.sleep(0.01), (seq, None))[1])
    svc.want()
    svc._thread.join(1.0)
    assert svc.running is always
    svc.stop()
    svc._thread.join(5.0)
    assert dropped == ["gestures"]


def test_the_camera_picture_comes_back_only_when_it_was_chosen(monkeypatch, asked):
    from gui import web_hud
    from memory import config_manager

    kept = {}
    monkeypatch.setattr(config_manager, "load_api_keys", lambda: kept)
    monkeypatch.setattr(config_manager, "_save_flag", kept.__setitem__)
    STATE.update(camera_backdrop=False)
    web_hud.enter_home()
    assert STATE.get("camera_backdrop") is False and asked == []
    web_hud.camera_backdrop(True)
    STATE.update(camera_backdrop=False)
    web_hud.enter_home()
    assert STATE.get("camera_backdrop") is True and asked == [True, True]
    web_hud.camera_backdrop(False)
    web_hud.enter_home()
    assert STATE.get("camera_backdrop") is False


def test_a_helper_process_nobody_uses_is_closed(monkeypatch):
    made = []

    class Proc:
        pass

    for spare, age in ((True, 2000), (True, 10), (False, 2000)):
        r = acc.Runner(spare=spare)
        r._proc, r.used_at = Proc(), 10_000 - age
        r.close = lambda r=r: setattr(r, "_proc", None)
        made.append(r)
    busy = acc.Runner(spare=True)
    busy._proc, busy.used_at = Proc(), 0
    busy.close = lambda: setattr(busy, "_proc", None)
    busy.busy.acquire()
    monkeypatch.setattr(acc, "_RUNNERS", [*made, busy])
    assert acc.close_spare(10_000) == 1
    assert [r._proc is None for r in (*made, busy)] == [True, False, False, False]


def test_loading_the_plugin_starts_no_process():
    from plugins import deep_think

    assert not hasattr(deep_think, "_prewarm")
    assert not any(t.name == "deep-think-warm" for t in threading.enumerate())


def test_the_disk_is_not_scanned_at_start(tmp_path):
    o = optimizer.Optimizer(store=tmp_path / "o.json", clock=lambda: 50.0)
    assert 50.0 - o.last_slow < optimizer.SLOW_EVERY


def test_a_fresh_program_list_is_not_read_again(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(installed_apps, "STORE", tmp_path / "apps.json")
    monkeypatch.setattr(installed_apps, "_cache", (0.0, []))
    monkeypatch.setattr(installed_apps, "_refresh_later", lambda delay=0.0: asked.append(delay))
    installed_apps.warm()
    assert asked == [0.0]
    installed_apps._save([installed_apps.App("A", "a", "appid")])
    installed_apps.warm()
    assert asked == [0.0]
    monkeypatch.setattr(installed_apps, "_saved_age", lambda: 1e9)
    installed_apps.warm()
    assert asked == [0.0, installed_apps.WARM_DELAY_S]


def test_the_wake_model_check_imports_nothing(monkeypatch):
    import builtins

    real = builtins.__import__

    def guard(name, *a, **k):
        assert name != "openwakeword"
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", guard)
    assert wake_word.is_ready() in (True, False)
