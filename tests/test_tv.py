import threading
import time
import types
import urllib.request

import pytest

from core import devices, hud_mirror, tv
from core.hud_state import HudState
from plugins import tv as plugin


@pytest.fixture
def mirror(monkeypatch, tmp_path):
    monkeypatch.setattr(hud_mirror, "KEY_FILE", tmp_path / "key")
    m = hud_mirror.HudMirror(port=0, state=HudState())
    assert m.start()
    m.port = m._server.server_address[1]
    monkeypatch.setattr(hud_mirror, "mirror", lambda: m)
    yield m
    m.stop()


@pytest.fixture
def adb(monkeypatch):
    """A TV that answers over ADB; `calls` is what it was asked, `says` overrides an answer."""
    box = types.SimpleNamespace(calls=[], says={}, on_open=None)

    def run(_adb, *args, timeout=8):
        line = " ".join(args)
        box.calls.append(line)
        for part, answer in box.says.items():
            if part in line:
                return answer
        if "get-state" in line:
            return 0, "device"
        if "resolve-activity" in line:
            return 0, "priority=0\ncom.phlox.tvwebbrowser/.MainActivity"
        if "am start" in line and box.on_open:
            box.on_open()
        return 0, "FOX TV" if "getprop" in line else ""

    monkeypatch.setattr(tv, "_run", run)
    monkeypatch.setattr(tv, "_adb", lambda: "adb")
    monkeypatch.setattr(tv, "target", lambda: "127.0.0.1:5555")
    monkeypatch.setattr(tv, "_allow_through_firewall", lambda: box.calls.append("firewall"))
    monkeypatch.setattr(tv, "ARRIVE_S", 0.4)
    return box


def test_success_only_after_the_tv_asked_for_the_page(mirror, adb):
    out = tv.show_hud()
    assert out != tv.ON_TV and "Firewall" in out and adb.calls[-1] == "firewall"

    adb.on_open = lambda: urllib.request.urlopen(mirror.url("127.0.0.1"), timeout=3).read()
    assert tv.show_hud() == tv.ON_TV
    assert any("KEYCODE_WAKEUP" in c for c in adb.calls)


@pytest.mark.parametrize("says, expected", [
    ({"get-state": (1, "error: device unauthorized.")}, "Always allow"),
    ({"get-state": (1, "error: device '127.0.0.1:5555' not found")}, "does not answer"),
    ({"resolve-activity": (0, "com.android.tv.frameworkpackagestubs/.Stubs$BrowserStub")}, "no web browser"),
    ({"resolve-activity": (0, "No activity found")}, "no web browser"),
    ({"am start": (0, "Error: Activity not started")}, "refused"),
])
def test_each_obstacle_is_named(mirror, adb, says, expected):
    adb.says = says
    assert expected in tv.show_hud()
    assert "firewall" not in adb.calls


def test_without_setup_it_says_what_to_do(monkeypatch, mirror):
    monkeypatch.setattr(tv, "target", lambda: "")
    assert "connect the TV" in tv.show_hud()
    monkeypatch.setattr(tv, "target", lambda: "10.0.0.5:5555")
    monkeypatch.setattr(tv, "_adb", lambda: None)
    assert "winget install Google.PlatformTools" in tv.show_hud()


def test_connect_finds_checks_and_saves(monkeypatch, adb):
    from memory import config_manager

    saved = {}
    monkeypatch.setattr(config_manager, "update_config", lambda **kw: saved.update(kw))
    monkeypatch.setattr(tv, "find", lambda: [])
    assert "Developer options" in tv.connect() and not saved
    monkeypatch.setattr(tv, "find", lambda: ["192.168.1.7", "192.168.1.9"])
    assert "Which one" in tv.connect() and not saved
    assert "not an address" in tv.connect("a b; rm") and not saved
    monkeypatch.setattr(tv, "find", lambda: ["192.168.1.7"])
    assert "FOX TV" in tv.connect() and saved == {"tv_adb": "192.168.1.7"}


def test_only_a_home_network_is_searched():
    assert tv.find(ip="8.8.8.8") == [] and tv.find(ip="100.100.1.2") == []


def test_a_phone_on_the_hud_is_not_the_tv():
    common = dict(tv_host="10.0.0.5:5555", tv_online=True, phone_token=False, phone_running=False,
                  muted=False, mic_name="", gestures_on=True, hands_seen=False)
    rows = {r[0].split(" ·")[0]: r[1] for r in devices.rows(viewers=1, tv_viewing=False, **common)}
    assert rows["TV"] == "CONNECTED" and rows["PHONE"] == "1 VIEWING"


def test_a_page_that_went_away_is_noticed(monkeypatch, mirror):
    monkeypatch.setattr(hud_mirror, "BEAT_S", 0.1)
    page = urllib.request.urlopen(mirror.url("127.0.0.1").replace("/?", "/events?"), timeout=3)
    page.readline()
    assert mirror.viewers == 1 and mirror.viewing("127.0.0.1") == 1
    page.close()
    until = time.monotonic() + 5
    while mirror.viewers and time.monotonic() < until:
        time.sleep(0.05)
    assert mirror.viewers == 0


def test_a_slow_tv_reports_by_itself(monkeypatch):
    gate, spoken = threading.Event(), threading.Event()
    said = []
    monkeypatch.setattr(tv, "ANSWER_S", 0.05)
    monkeypatch.setattr(tv, "show_hud", lambda: gate.wait(5) and "The TV has no web browser.")
    player = types.SimpleNamespace(request_say=lambda text: (said.append(text), spoken.set()))
    assert "do not say it is done" in plugin.run({"action": "show"}, player)
    gate.set()
    assert spoken.wait(5) and "no web browser" in said[0]


def test_phone_link_by_voice():
    sent = []
    win = types.SimpleNamespace(_web_action_sig=types.SimpleNamespace(emit=sent.append))
    assert "on the screen" in plugin.run({"action": "phone"}, types.SimpleNamespace(_win=win))
    assert sent == [{"type": "phone_open"}]
