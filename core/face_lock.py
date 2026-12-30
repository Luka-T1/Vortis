from __future__ import annotations

import ctypes
import threading
import time
import urllib.request
from pathlib import Path

HOME = Path.home() / ".vortis"
MODELS = HOME / "models"
ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models/"
DETECTOR = ("face_detection_yunet_2023mar.onnx", ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx")
RECOGNIZER = ("face_recognition_sface_2021dec.onnx", ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx")
MATCH = 0.40
CHECK_EVERY = 20.0
HELD_CHECK_EVERY = 3.0     # while input is held: let the owner back in quickly
AWAY_SECONDS = 120.0
STRANGER_HITS = 2
FAILS_TO_RELEASE = 3       # a camera that stops working never locks the owner out
PIN_GRACE = 900.0          # after the PIN opened the lock: the face may not be seen for this long
HOLD = "face lock"


def _model(name: str, url: str) -> Path:
    path = MODELS / name
    if not path.exists() or path.stat().st_size < 10000:
        MODELS.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(path)
    return path


class Faces:
    def __init__(self):
        import cv2

        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN.create(str(_model(*DETECTOR)), "", (320, 320), 0.8, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(_model(*RECOGNIZER)), "")

    def features(self, frame) -> list:
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        out = []
        for face in ([] if faces is None else faces):
            aligned = self.recognizer.alignCrop(frame, face)
            out.append(self.recognizer.feature(aligned).flatten())
        return out


def cosine(a, b) -> float:
    import numpy as np

    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def classify(features: list, owner: list, match: float = MATCH) -> str:
    if not features:
        return "none"
    best = max((cosine(f, o) for f in features for o in owner), default=-1.0)
    return "owner" if best >= match else "stranger"


class Decider:
    def __init__(self, away: float = AWAY_SECONDS, hits: int = STRANGER_HITS):
        self.away, self.hits = away, hits
        self.last_owner = time.monotonic()
        self.strangers = 0

    def step(self, seen: str, now: float) -> str:
        if seen == "owner":
            self.last_owner, self.strangers = now, 0
            return ""
        self.strangers = self.strangers + 1 if seen == "stranger" else 0
        if self.strangers >= self.hits:
            return "stranger"
        if now - self.last_owner >= self.away:
            return "away"
        return ""

    def reset(self, now: float) -> None:
        self.last_owner, self.strangers = now, 0


def lock_screen() -> bool:
    try:
        return bool(ctypes.windll.user32.LockWorkStation())
    except Exception:
        return False


class FaceLock:
    def __init__(self, log=print):
        self.log = log
        self._faces: Faces | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # The owner's face template lives only in memory: nothing derived from
        # the webcam is ever written to disk, so it is enrolled again per run.
        self._owner: list = []

    def faces(self) -> Faces:
        if self._faces is None:
            self._faces = Faces()
        return self._faces

    def owner(self) -> list:
        return list(self._owner)

    def forget(self) -> None:
        self._owner = []

    def enroll(self, shots: int = 10) -> int:
        from core import webcam

        found = []
        for frame in webcam.frames(shots, 0.25):
            feats = self.faces().features(frame)
            if len(feats) == 1:
                found.append(feats[0])
        if len(found) < 3:
            raise RuntimeError("I could not see one clear face; sit in front of the webcam in good light")
        self._owner = found
        return len(found)

    def look(self) -> str:
        from core import webcam

        owner = self.owner()
        if not owner:
            raise RuntimeError("no face is enrolled yet")
        feats = []
        for frame in webcam.frames(2, 0.3):
            feats += self.faces().features(frame)
        return classify(feats, owner)

    @property
    def armed(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def arm(self) -> None:
        if not self.owner():
            raise RuntimeError("no face is enrolled yet")
        if self.armed:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, daemon=True, name="face-lock")
        self._thread.start()

    def disarm(self) -> None:
        self._stop.set()
        _release_input()

    def _watch(self) -> None:
        from core import sensors

        decider = Decider()
        self.log("SYS: face lock on")
        sensors.start("face lock", "camera", stop=self.disarm)
        try:
            self._watch_loop(decider)
        finally:
            _release_input()
            sensors.stop("face lock")
        self.log("SYS: face lock off")

    def _watch_loop(self, decider) -> None:
        """Owner away: the assistant's input is held (core/inputlock) until the
        owner's face is seen again. Someone else at the PC: input held and the
        Windows session locked. `face_lock_windows` in the settings also locks
        Windows when the owner is merely away (the behaviour before the input
        lock)."""
        from core import inputlock

        fails = 0
        while not self._stop.wait(HELD_CHECK_EVERY if inputlock.held() else CHECK_EVERY):
            try:
                seen = self.look()
                fails = 0
            except Exception as e:
                fails += 1
                self.log(f"SYS: face lock check failed: {e}")
                if fails >= FAILS_TO_RELEASE and inputlock.holder()[0] == HOLD:
                    self.log("SYS: face lock cannot see through the camera, input unlocked")
                    _release_input()
                continue
            if seen == "owner" and inputlock.holder()[0] == HOLD:
                _release_input()
                self.log("SYS: face lock: welcome back, input unlocked")
            opened, now = inputlock.pin_opened_at(), time.monotonic()
            if opened and seen != "owner" and now - opened < PIN_GRACE:
                decider.reset(now)      # the PIN proved who is here; the light or the face did not
                continue
            why = decider.step(seen, now)
            if not why:
                continue
            if not inputlock.held():
                self.log(f"SYS: face lock: {'someone else at the PC' if why == 'stranger' else 'you left'}, "
                         "input locked until I see you")
            inputlock.hold(HOLD, "someone else is at the PC" if why == "stranger" else "the owner is away")
            if why == "stranger" or _windows_when_away():
                lock_screen()
                decider.reset(time.monotonic())
                self._stop.wait(60)


def _release_input() -> None:
    try:
        from core import inputlock

        inputlock.release(HOLD)
    except Exception:
        pass


def _windows_when_away() -> bool:
    try:
        from memory.config_manager import load_api_keys

        return bool(load_api_keys().get("face_lock_windows", False))
    except Exception:
        return False


_instance: FaceLock | None = None


def instance(log=print) -> FaceLock:
    global _instance
    if _instance is None:
        _instance = FaceLock(log)
    return _instance
