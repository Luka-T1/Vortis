from __future__ import annotations

import threading
import time
from pathlib import Path

FRAME_SIZE = (640, 360)
WARMUP = 5
LINGER = 4.0
RETRY = 3.0
FRESH = 0.5
STILL_SECONDS = 2.5       # a picture unchanged this long: the camera froze
STILL_AGAIN = 30.0        # and it is opened again at most this often


def _index() -> int:
    """The camera to open: the one the user chose by name (core/cameras),
    else the saved camera_index, else the first camera that
    really films (cameras.auto_index)."""
    try:
        from core import cameras

        picked = cameras.chosen()
        if picked is not None:
            return picked
    except Exception:
        pass
    try:
        from memory.config_manager import load_api_keys

        saved = load_api_keys().get("camera_index")
        if saved is not None:
            return int(saved)
    except Exception:
        pass
    try:
        from core import cameras

        return cameras.auto_index()
    except Exception:
        return 0


def _backend(cv2) -> int:
    try:
        from core import cameras

        return cameras.backend()
    except Exception:
        return cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else cv2.CAP_ANY


def _busy_note() -> str:
    try:
        from core import cameras

        holder = cameras.in_use_by()
    except Exception:
        holder = ""
    return f" ({holder} is using a camera)" if holder else ""


def _fast():
    """The camera opened for the most frames a second, or None for the usual way."""
    try:
        from core import cameras
        from memory.config_manager import load_api_keys

        if load_api_keys().get("camera_fast", True) is False:
            return None
        cam = cameras.open_fast(_index(), (*FRAME_SIZE, 30))
        if cam is None:
            return None
        ok, frame = cam.read()
        if ok and frame is not None and frame.shape[1] <= FRAME_SIZE[0] * 1.5:
            return cam
        cam.release()                # it insists on a big picture, which costs more than it gives
    except Exception as e:
        print(f"[Camera] fast opening failed: {type(e).__name__}: {e}")
    return None


class _Still:
    """Has the picture stopped? A real sensor has noise, so two frames always differ."""

    def __init__(self):
        self.prev, self.since, self.told = None, 0.0, -STILL_AGAIN

    def frozen(self, frame, now: float) -> bool:
        h, w = frame.shape[:2]
        cur = frame[h // 3:h - h // 3, w // 3:w - w // 3].tobytes()
        if cur != self.prev:
            self.prev, self.since = cur, now
            return False
        if now - self.since < STILL_SECONDS or now - self.told < STILL_AGAIN:
            return False
        self.told, self.prev = now, None
        return True


class _Hub:
    def __init__(self):
        self._cond = threading.Condition()
        self._needs: dict[str, float] = {}
        self._thread: threading.Thread | None = None
        self._frame = None
        self._seq = 0
        self._at = 0.0
        self._fails = 0
        self._reopen = False
        self.error = ""

    def need(self, name: str, fps: float) -> None:
        with self._cond:
            self._needs[name] = max(0.5, float(fps))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="camera")
                self._thread.start()
            self._cond.notify_all()

    def reopen(self) -> None:
        """Open the camera again (another one was chosen); no-op when idle."""
        with self._cond:
            self._reopen = True
            self._cond.notify_all()

    def drop(self, name: str) -> None:
        with self._cond:
            if self._needs.pop(name, None) is not None:
                self._cond.notify_all()

    def mark(self, fresh: float = FRESH) -> int:
        with self._cond:
            if self._frame is not None and time.monotonic() - self._at < fresh:
                return self._seq - 1
            return self._seq

    def latest(self, after: int, timeout: float) -> tuple[int, object]:
        end = time.monotonic() + timeout
        with self._cond:
            fails = self._fails
            while self._seq <= after and self._fails == fails:
                left = end - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(left)
            if self._seq > after:
                return self._seq, self._frame
            return after, None

    def _fps(self) -> float:
        return max(self._needs.values(), default=0.0)

    def _open(self):
        import cv2

        cam = _fast()
        if cam is not None:
            return cam
        cam = cv2.VideoCapture(_index(), _backend(cv2))
        if not cam.isOpened():
            cam.release()
            return None
        cam.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_SIZE[0])
        cam.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_SIZE[1])
        cam.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        for _ in range(WARMUP):
            cam.read()
        return cam

    def _fail(self, why: str) -> None:
        with self._cond:
            self.error = why
            self._fails += 1
            self._cond.notify_all()

    def _publish(self, frame) -> None:
        with self._cond:
            self._frame, self._at = frame, time.monotonic()
            self._seq += 1
            self.error = ""
            self._cond.notify_all()

    def _run(self) -> None:
        cam = None
        idle = None
        still = _Still()
        try:
            while True:
                with self._cond:
                    fps = self._fps()
                    if fps <= 0 and cam is not None:
                        now = time.monotonic()
                        idle = idle or now
                        if now - idle < LINGER:
                            self._cond.wait(LINGER - (now - idle))
                            continue
                if fps <= 0:
                    if cam is not None:
                        cam.release()
                        cam = None
                    with self._cond:
                        if self._fps() <= 0:
                            self._thread = None
                            return
                    continue
                idle = None
                with self._cond:
                    again, self._reopen = self._reopen, False
                if again and cam is not None:
                    cam.release()
                    cam = None
                if cam is None:
                    cam = self._open()
                    if cam is None:
                        self._fail("the PC webcam is not available" + _busy_note())
                        with self._cond:
                            self._cond.wait(RETRY)
                        continue
                tick = time.monotonic()
                ok, frame = cam.read()
                if not ok or frame is None:
                    cam.release()
                    cam = None
                    self._fail("the webcam gave no picture")
                    time.sleep(1.0)
                    continue
                if still.frozen(frame, tick):
                    print("[Camera] the picture froze, opening the camera again")
                    cam.release()
                    cam = None
                    continue
                self._publish(frame)
                spare = 1.0 / fps - (time.monotonic() - tick)
                if spare > 0:
                    with self._cond:
                        self._cond.wait(spare)
        finally:
            if cam is not None:
                cam.release()
            with self._cond:
                if self._thread is threading.current_thread():
                    self._thread = None


HUB = _Hub()


def need(name: str, fps: float = 15.0) -> None:
    HUB.need(name, fps)


def drop(name: str) -> None:
    HUB.drop(name)


def reopen() -> None:
    HUB.reopen()


def mark(fresh: float = FRESH) -> int:
    return HUB.mark(fresh)


def latest(after: int = 0, timeout: float = 5.0):
    return HUB.latest(after, timeout)


def error() -> str:
    return HUB.error


def frames(count: int = 1, gap: float = 0.15) -> list:
    name = f"snapshot-{threading.get_ident()}"
    need(name, 15.0)
    out = []
    try:
        seq = mark()
        for i in range(count):
            seq, frame = latest(seq, 8.0)
            if frame is None:
                break
            out.append(frame.copy())
            if i + 1 < count:
                time.sleep(gap)
    finally:
        drop(name)
    if not out:
        raise RuntimeError(error() or "the webcam gave no picture")
    return out


def snapshot(path: Path, private: bool = True) -> Path:
    """Save one picture. Snapshots are meant for models, so faces are blurred unless the user opted out."""
    import cv2

    frame = frames(1)[0]
    if private:
        from core import privacy

        frame = privacy.camera_frame(frame)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), frame):
        raise RuntimeError("could not save the picture")
    return path
