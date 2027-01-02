"""Webcam hand tracking that turns gestures into assistant actions.

Runs on its own thread with MediaPipe's gesture recognizer on the CPU and
reads frames from the shared camera in core.webcam.
"""
from __future__ import annotations

import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from core import webcam
from core.gesture_modes import Router, both_pinched, router
from core.gestures import Frame, Interpreter, load_bindings
from core.hand_order import HandOrder, HandWatch

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
             "gesture_recognizer/float16/1/gesture_recognizer.task")
MODEL_PATH = Path.home() / ".vortis" / "models" / "gesture_recognizer.task"
TARGET_FPS = 20
IDLE_FPS = 4
IDLE_AFTER = 1.5
REFRESH_IDLE = 2.0        # with no hand and a still picture, look again this often
RETRY = 3.0
OFF_AFTER = 180.0
SIDE_SCORE = 0.8          # below this "left or right" is a guess, and a guess must not end a pinch


class LatencyMeter:
    def __init__(self, every: float = 10.0):
        self.every = every
        self.last_ms = 0.0
        self.avg_ms = 0.0
        self._sum = 0.0
        self._n = 0
        self._t: Optional[float] = None

    def add(self, ms: float, now: float) -> Optional[float]:
        self.last_ms = ms
        if self._t is None:
            self._t = now
        self._sum += ms
        self._n += 1
        if now - self._t < self.every:
            return None
        self.avg_ms = self._sum / self._n
        self._sum, self._n, self._t = 0.0, 0, now
        return self.avg_ms


def ensure_model() -> Path:
    if MODEL_PATH.exists() and MODEL_PATH.stat().st_size > 1_000_000:
        return MODEL_PATH
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MODEL_PATH.with_suffix(".part")
    urllib.request.urlretrieve(MODEL_URL, tmp)
    tmp.replace(MODEL_PATH)
    return MODEL_PATH


def available() -> bool:
    from importlib.util import find_spec

    return find_spec("cv2") is not None and find_spec("mediapipe") is not None


class Recogniser:
    """One, two or an occasional look for a second hand, see hand_order.HandWatch."""

    def __init__(self):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        model = ensure_model()

        def make(hands: int, mode):
            return vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
                base_options=BaseOptions(model_asset_path=str(model)),
                running_mode=mode,
                num_hands=hands,
                min_hand_detection_confidence=0.6,
                min_tracking_confidence=0.5,
            ))

        self._mp = mp
        self._one = make(1, vision.RunningMode.VIDEO)
        self._two = make(2, vision.RunningMode.VIDEO)
        self._look = make(2, vision.RunningMode.IMAGE)
        self.watch = HandWatch()

    @staticmethod
    def count(result, aspect: float) -> int:
        return len(HandOrder.distinct([([(p.x, p.y) for p in lms],) for lms in result.hand_landmarks or []], aspect))

    def read(self, rgb, ts: int):
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        aspect = rgb.shape[1] / max(1, rgb.shape[0])
        now = ts / 1000.0
        if self.watch.two(now):
            result = self._two.recognize_for_video(image, ts)
        else:
            result = self._look.recognize(image) if self.watch.look() else None
            if result is None or self.count(result, aspect) < 2:
                result = self._one.recognize_for_video(image, ts)
        self.watch.saw(self.count(result, aspect), now)
        return result

    def close(self) -> None:
        for r in (self._one, self._two, self._look):
            r.close()


class GestureService:
    def __init__(self, on_action: Callable[[str, str], None],
                 on_pointer: Optional[Callable[[float, float], None]] = None,
                 log: Callable[[str], None] = print,
                 on_status: Optional[Callable[[int, str, float, bool], None]] = None,
                 on_drag: Optional[Callable[[float, float], None]] = None):
        self.on_action = on_action
        self.on_pointer = on_pointer
        self.on_status = on_status
        self.on_drag = on_drag
        self._status_t = 0.0
        self._grip: Optional[tuple] = None
        self.latency = LatencyMeter()
        self.log = log
        self.bindings = load_bindings()
        self.router: Router = router()
        self.order = HandOrder()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.always = False
        self._wanted = 0.0

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def want(self, on: bool = True) -> None:
        if not on:
            self.stop()
            return
        self._wanted = time.monotonic()
        self.start()

    @property
    def pointer(self) -> bool:
        return self.router.air_mouse

    def start(self) -> None:
        if self.running:
            return
        old, self._stop = self._thread, threading.Event()
        self._thread = threading.Thread(target=self._run_after, args=(old,), daemon=True, name="gestures")
        self._thread.start()

    def _run_after(self, old: Optional[threading.Thread]) -> None:
        if old is not None and old.is_alive():
            old.join(10.0)
        self._run()

    def stop(self) -> None:
        self._stop.set()

    def _recognizer(self) -> Recogniser:
        return Recogniser()

    def _run(self) -> None:
        import cv2

        stop = self._stop
        try:
            recogniser = self._recognizer()
        except Exception as e:
            self.log(f"SYS: hand gestures unavailable: {e}")
            return
        interpreter = Interpreter()
        start = time.monotonic()
        last_ts = 0
        seen = time.monotonic()
        lowered = False
        seq = 0
        fps = 0.0
        self.log("SYS: hand gestures on.")
        from core import sensors
        from core.stillness import Stillness

        still = Stillness(REFRESH_IDLE)
        sensors.start("gestures", "camera", stop=stop.set)
        try:
            while not stop.is_set():
                if not self.always and time.monotonic() - max(seen, self._wanted) > OFF_AFTER:
                    self.log("SYS: hand gestures off, no hand for a while.")
                    stop.set()
                    break
                want = TARGET_FPS if time.monotonic() - seen < IDLE_AFTER else IDLE_FPS
                if want != fps:
                    fps = want
                    webcam.need("gestures", fps)
                tick = time.monotonic()
                seq, frame = webcam.latest(seq, 3.0)
                if frame is None:
                    # No picture: the hand is not known to be there any more.
                    # A HUD pointer left "on" would keep the HUD in hand mode
                    # and ignore the mouse.
                    self._drop_hand()
                    if webcam.error():
                        stop.wait(RETRY)
                    continue
                if fps == IDLE_FPS and not still.moved(frame):
                    stop.wait(max(0.0, 1.0 / fps - (time.monotonic() - tick)))
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ts = max(last_ts + 1, int((time.monotonic() - start) * 1000))
                last_ts = ts
                try:
                    began = time.perf_counter()
                    result = recogniser.read(rgb, ts)
                    avg = self.latency.add((time.perf_counter() - began) * 1000.0, time.monotonic())
                    if avg is not None:
                        self.log(f"SYS: gesture recognizer {avg:.1f} ms per frame")
                except Exception as e:
                    self.log(f"SYS: gesture frame failed: {e}")
                    time.sleep(1)
                    continue
                self.router.aspect = frame.shape[1] / max(1, frame.shape[0])
                self._handle(interpreter, result, ts)
                now = time.monotonic()
                if not lowered and now - start > 8:
                    lowered = True
                    threading.Thread(target=self._demote, daemon=True, name="demote").start()
                if result.hand_landmarks:
                    seen = now
                spare = 1.0 / fps - (time.monotonic() - tick)
                if spare > 0:
                    stop.wait(spare)
        finally:
            self._drop_hand()
            webcam.drop("gestures")
            sensors.stop("gestures")
            recogniser.close()

    def _drop_hand(self) -> None:
        try:
            self.router.lost()
        except Exception as e:
            self.log(f"SYS: hand reset failed: {e}")

    def _demote(self) -> None:
        from core import lowprio

        known = {t.native_id for t in threading.enumerate() if t.native_id}
        self.log(f"SYS: lowered {lowprio.demote_hot(known)} busy native threads")

    def _handle(self, interpreter: Interpreter, result, ts: int) -> None:
        hands = []
        for i, lms in enumerate(result.hand_landmarks or []):
            points = [(1.0 - p.x, p.y, p.z) for p in lms]
            top = result.gestures[i][0] if result.gestures and result.gestures[i] else None
            hand = result.handedness[i][0] if result.handedness and result.handedness[i] else None
            side = hand.category_name if hand and hand.score >= SIDE_SCORE else ""
            hands.append((points, top.category_name if top else "None", top.score if top else 0.0, side))
        hands = self.order.sort(hands, self.router.aspect)
        self._report(hands)
        if self.router.shape is None:
            self.router.shape = self._on_shape
        try:
            self.router.feed(hands)
        except Exception as e:
            self.log(f"SYS: hand control failed: {e}")
        if not hands:
            interpreter.push(Frame(ts, "None", 0.0, []))
            return
        points, label, score, side = hands[0]
        second = hands[1][0] if len(hands) > 1 else None
        if both_pinched(hands, self.router.aspect):
            interpreter.push(Frame(ts, "None", 0.0, []))     # they hold a body, a page or a part, not the window
            return
        event = interpreter.push(Frame(ts, label, score, points, side, second))
        if not event or event.gesture == "pinch":
            return
        action = self.router.binding(event.gesture, self.bindings.get(event.gesture, "none"))
        if action == "toggle_pointer" and self.router.scrolling():
            return
        if action == "toggle_pointer":
            self.router.air_mouse = not self.router.air_mouse
        if action.startswith("desk_"):
            if self.router.desktop_action(action):
                self.log(f"SYS: desktop {action[5:]}")
            return
        if action != "none":
            try:
                self.on_action(action, event.gesture)
            except Exception as e:
                self.log(f"SYS: gesture action {action} failed: {e}")

    def _on_shape(self, shape: dict) -> None:
        import threading

        from core import airshape

        self.log(f"SYS: air shape {airshape.describe(shape)}")

        def work():
            from core.inventor.service import service

            self.log(f"SYS: {service().run('air_draw', {'shape': shape})}")

        threading.Thread(target=work, daemon=True, name="air-shape").start()

    def _report(self, hands: list) -> None:
        if not self.on_status:
            return
        now = time.monotonic()
        if now - self._status_t < 0.25:
            return
        self._status_t = now
        label, score = (hands[0][1], hands[0][2]) if hands else ("", 0.0)
        try:
            self.on_status(len(hands), "" if label == "None" else label, float(score), self._grip is not None)
        except Exception:
            pass
