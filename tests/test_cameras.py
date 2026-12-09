from __future__ import annotations

import time

from core import cameras

CAMS = [{"index": 0, "name": "HP HD Camera"}, {"index": 1, "name": "OBS Virtual Camera"},
        {"index": 2, "name": "USB Camera"}, {"index": 3, "name": "USB Camera (2)"}]


def test_find_by_number_name_and_words():
    assert cameras.find("camera 2", CAMS)["name"] == "OBS Virtual Camera"
    assert cameras.find("2", CAMS)["index"] == 1
    assert cameras.find("hp hd camera", CAMS)["index"] == 0
    assert cameras.find("obs", CAMS)["index"] == 1
    assert cameras.find("the OBS camera", CAMS)["index"] == 1


def test_find_refuses_ambiguous_or_unknown():
    assert cameras.find("usb", CAMS) is None          # two USB cameras
    assert cameras.find("droidcam", CAMS) is None
    assert cameras.find("camera 9", CAMS) is None
    assert cameras.find("", CAMS) is None


def test_chosen_by_name_then_number(monkeypatch):
    import memory.config_manager as cm
    cfg = {"camera_name": "OBS Virtual Camera", "camera_index": 0}
    monkeypatch.setattr(cm, "load_api_keys", lambda: dict(cfg))
    assert cameras.chosen(CAMS) == 1
    cfg["camera_name"] = "Unplugged Cam"
    assert cameras.chosen(CAMS) is None
    cfg.update(camera_name="", camera_index=2)
    assert cameras.chosen(CAMS) == 2


def test_webcam_index_prefers_the_named_choice(monkeypatch):
    from core import webcam
    monkeypatch.setattr(cameras, "chosen", lambda cams=None: 3)
    assert webcam._index() == 3
    monkeypatch.setattr(cameras, "chosen", lambda cams=None: None)
    import memory.config_manager as cm
    monkeypatch.setattr(cm, "load_api_keys", lambda: {"camera_index": 1})
    assert webcam._index() == 1


def test_plugin_use_saves_and_reopens(monkeypatch):
    import plugins.cameras as P
    from core import webcam
    saved, reopened = [], []
    monkeypatch.setattr(cameras, "_cache", (time.monotonic(), [dict(c) for c in CAMS]))
    monkeypatch.setattr(cameras, "list_cameras", lambda refresh=False: [dict(c) for c in CAMS])
    monkeypatch.setattr(cameras, "save_choice", lambda i, n="": saved.append((i, n)))
    monkeypatch.setattr(webcam, "reopen", lambda: reopened.append(1))
    r = P.run({"action": "use", "camera": "obs"})
    assert "OBS Virtual Camera" in r and saved == [(1, "OBS Virtual Camera")] and reopened
    r = P.run({"action": "use", "camera": "usb"})
    assert "Nothing was changed" in r and len(saved) == 1
    assert "Cameras:" in P.run({"action": "list"})


def test_v4l_list_skips_metadata_nodes(tmp_path):
    for n, name, idx in ((0, "Integrated Webcam", "0"), (1, "Integrated Webcam", "1"), (2, "Capture", "0")):
        d = tmp_path / f"video{n}"
        d.mkdir()
        (d / "name").write_text(name)
        (d / "index").write_text(idx)
    cams = cameras._v4l_cameras(tmp_path)
    assert [c["index"] for c in cams] == [0, 2]
