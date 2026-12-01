from __future__ import annotations

import gc
import threading
import time
from contextlib import contextmanager
from pathlib import Path

CAMERA_INDEX = 0
_lock = threading.Lock()
_service = {"ref": None, "looked": False}
_live = {"frame": None, "at": 0.0}
LIVE_FRESH = 2.0
_listeners: list = []
_releasers: list = []


def _gestures():
    if not _service["looked"]:
        _service["looked"] = True
        try:
            from core.gesture_service import GestureService
            _service["ref"] = next((o for o in gc.get_objects() if isinstance(o, GestureService)), None)
        except Exception:
            _service["ref"] = None
    return _service["ref"]


def subscribe(fn) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def on_borrow(fn) -> None:
    if fn not in _releasers:
        _releasers.append(fn)


def release_others() -> None:
    for fn in list(_releasers):
        try:
            fn()
        except Exception as e:
            print(f"[Camera] release: {e}")


@contextmanager
def borrowed():
    import cv2

    with _lock:
        release_others()
        svc = _gestures()
        if svc is not None:
            svc.pause()
            time.sleep(0.6)
        backend = cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else cv2.CAP_ANY
        cam = cv2.VideoCapture(CAMERA_INDEX, backend)
        try:
            if not cam.isOpened():
                raise RuntimeError("the PC webcam is not available")
            for _ in range(6):
                cam.read()
            yield cam
        finally:
            cam.release()
            if svc is not None:
                svc.resume()


def publish(frame) -> None:
    _live["frame"], _live["at"] = frame, time.monotonic()
    for fn in list(_listeners):
        try:
            fn(frame)
        except Exception as e:
            print(f"[Camera] listener: {e}")


def _streamed():
    if _live["frame"] is not None and time.monotonic() - _live["at"] < LIVE_FRESH:
        return _live["frame"]
    return None


def frames(count: int = 1, gap: float = 0.15) -> list:
    if _streamed() is not None:
        out = []
        for i in range(count):
            out.append(_streamed().copy())
            if i + 1 < count:
                time.sleep(gap)
        return out
    out = []
    with borrowed() as cam:
        for i in range(count):
            ok, frame = cam.read()
            if ok:
                out.append(frame)
            if i + 1 < count:
                time.sleep(gap)
    if not out:
        raise RuntimeError("the webcam gave no picture")
    return out


def snapshot(path: Path) -> Path:
    import cv2

    frame = frames(1)[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), frame):
        raise RuntimeError("could not save the picture")
    return path
