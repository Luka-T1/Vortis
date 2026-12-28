import socket
import time

from core import devices


def base(**kw):
    args = dict(tv_host="10.0.0.5:5555", tv_online=True, viewers=0, tv_viewing=False, phone_token=True,
                phone_running=True, muted=False, mic_name="Headset", gestures_on=True,
                hands_seen=False)
    args.update(kw)
    return {r[0].split(" ·")[0]: r for r in devices.rows(**args)}


def test_every_row_has_status_and_hint_when_missing():
    r = base(tv_host="", phone_token=False, muted=True, gestures_on=False)
    for name in ("MICROPHONE", "CAMERA", "TV", "PHONE"):
        assert r[name][2] is False and r[name][3], name
    assert r["TV"][1] == "NOT SET"
    assert r["PHONE"][1] == "NOT PAIRED"


def test_connected_states():
    r = base(viewers=2, tv_viewing=True, hands_seen=True)
    assert r["TV"][1] == "SHOWING HUD" and r["TV"][2]
    assert r["PHONE"][1] == "2 VIEWING"
    assert r["CAMERA"][1] == "TRACKING"
    assert r["MICROPHONE"][1] == "HEADSET"
    assert base(tv_online=False)["TV"][1] == "OFFLINE"


def test_tv_probe_reaches_a_listening_port():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    host = f"127.0.0.1:{srv.getsockname()[1]}"
    p = devices.TvProbe(every=0)
    assert p.poll(host) in (None, True)   # the answer may already be in
    for _ in range(50):
        if p.online is not None:
            break
        time.sleep(0.02)
    assert p.online is True
    srv.close()
    p2 = devices.TvProbe(every=0, timeout=0.3)
    p2.poll(host)
    for _ in range(50):
        if p2.online is not None:
            break
        time.sleep(0.02)
    assert p2.online is False
