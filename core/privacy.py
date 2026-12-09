from __future__ import annotations

import io
import re
import sys
import threading
import time

# Window-title keywords. English first; Serbian words (prijemno, posta, lozink, banka, kontakti, imenik, ...)
# are included because window titles can be Serbian.
SENSITIVE_TITLE = re.compile(
    r"gmail|outlook|inbox|prijemno|po[sš]ta|\bmail\b|thunderbird|yahoo mail|proton ?mail|"
    r"whatsapp|viber|telegram|messenger|signal|discord|instagram|facebook|"
    r"1password|bitwarden|keepass|lastpass|dashlane|password|lozink|credential|"
    r"bank|banka|e-?banking|paypal|revolut|wise\b|raiffeisen|intesa|unicredit|otp banka|"
    r"kontakti|contacts|imenik",
    re.I,
)
SENSITIVE_EXE = re.compile(
    r"outlook|olk|thunderbird|whatsapp|viber|telegram|signal|discord|1password|bitwarden|keepass|"
    r"lastpass|dashlane|mailspring|hxoutlook",
    re.I,
)
SELF_TITLES = re.compile(r"^(jarvis|vortis)\b", re.I)

_faces = None
_faces_lock = threading.Lock()


def _windows() -> list[dict]:
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    out: list[dict] = []

    def exe_of(hwnd) -> str:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value.rsplit("\\", 1)[-1]
            return ""
        finally:
            kernel32.CloseHandle(h)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        if rect.right - rect.left < 40 or rect.bottom - rect.top < 40:
            return True
        out.append({"title": title, "exe": exe_of(hwnd),
                    "rect": (rect.left, rect.top, rect.right, rect.bottom)})
        return True

    user32.EnumWindows(cb, 0)
    return out


def sensitive(win: dict) -> bool:
    title = win.get("title") or ""
    if SELF_TITLES.search(title):
        return False
    return bool(SENSITIVE_TITLE.search(title) or SENSITIVE_EXE.search(win.get("exe") or ""))


def _covers(outer, inner) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def sensitive_rects(windows: list[dict] | None = None) -> list[tuple[int, int, int, int]]:
    wins = _windows() if windows is None else windows
    out = []
    for i, w in enumerate(wins):
        if not sensitive(w):
            continue
        if any(_covers(above["rect"], w["rect"]) and not sensitive(above) for above in wins[:i]):
            continue
        out.append(w["rect"])
    return out


def password_rects() -> list[tuple[int, int, int, int]]:
    try:
        from core import screenview

        view = screenview.look(budget_s=0.4, allow_ocr=False)
        scale = screenview.scale_factor() or 1.0
        out = []
        for el in getattr(view, "elements", None) or []:
            if getattr(el, "protected", False):
                l, t = el.left / scale, el.top / scale
                out.append((int(l) - 8, int(t) - 8, int(l + el.width / scale) + 8, int(t + el.height / scale) + 8))
        return out
    except Exception:
        return []


def blur_regions(img, rects, origin=(0, 0)):
    from PIL import ImageFilter

    w, h = img.size
    ox, oy = origin
    for left, top, right, bottom in rects:
        box = (max(0, left - ox), max(0, top - oy), min(w, right - ox), min(h, bottom - oy))
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            continue
        region = img.crop(box)
        small = region.resize((max(1, region.width // 24), max(1, region.height // 24)))
        img.paste(small.resize(region.size).filter(ImageFilter.GaussianBlur(6)), box)
    return img


def redact_screen(png: bytes, origin=(0, 0)) -> tuple[bytes, int]:
    from PIL import Image

    rects = sensitive_rects() + password_rects()
    if not rects:
        return png, 0
    img = Image.open(io.BytesIO(png)).convert("RGB")
    blur_regions(img, rects, origin)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), len(rects)


def _detector():
    global _faces
    with _faces_lock:
        if _faces is None:
            import cv2

            try:
                from core.face_lock import DETECTOR, MODELS

                path = MODELS / DETECTOR[0]
                if not path.exists():
                    raise FileNotFoundError(path)
                yunet = cv2.FaceDetectorYN.create(str(path), "", (320, 320), 0.6, 0.3, 5000)
                _faces = ("yunet", yunet)
            except Exception:
                _faces = ("haar", cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml"))
        return _faces


def face_boxes(frame) -> list[tuple[int, int, int, int]]:
    import cv2

    kind, det = _detector()
    h, w = frame.shape[:2]
    boxes = []
    if kind == "yunet":
        det.setInputSize((w, h))
        _, faces = det.detect(frame)
        for f in [] if faces is None else faces:
            x, y, fw, fh = (int(v) for v in f[:4])
            boxes.append((x, y, x + fw, y + fh))
    else:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        for x, y, fw, fh in det.detectMultiScale(gray, 1.1, 5, minSize=(40, 40)):
            boxes.append((int(x), int(y), int(x + fw), int(y + fh)))
    pad = []
    for x1, y1, x2, y2 in boxes:
        dx, dy = int((x2 - x1) * 0.35), int((y2 - y1) * 0.45)
        pad.append((max(0, x1 - dx), max(0, y1 - dy), min(w, x2 + dx), min(h, y2 + dy)))
    return pad


_hands = None
_hands_lock = threading.Lock()
_last_faces: tuple[float, list] = (0.0, [])
_last_lock = threading.Lock()
FACE_HOLD_S = 1.0


def _hand_detector():
    """MediaPipe hand landmarks, only when the package and its model file are already on the machine."""
    global _hands
    with _hands_lock:
        if _hands is None:
            try:
                from core import gesture_service

                if not gesture_service.available() or not gesture_service.MODEL_PATH.exists():
                    raise RuntimeError("no hand model")
                from mediapipe.tasks.python import BaseOptions, vision

                options = vision.GestureRecognizerOptions(
                    base_options=BaseOptions(model_asset_path=str(gesture_service.MODEL_PATH)),
                    running_mode=vision.RunningMode.IMAGE,
                    num_hands=2,
                    min_hand_detection_confidence=0.5,
                )
                _hands = vision.GestureRecognizer.create_from_options(options)
            except Exception:
                _hands = False
        return _hands or None


class _Coarse(list):
    """Hand outlines from the palm-box fallback: rougher than MediaPipe's
    landmarks, so they never unblur the middle of a face (see hide_faces)."""


def hand_regions(frame) -> list:
    """Convex outlines (Nx2 int arrays, pixels) of the hands in a BGR frame; empty when no detector is available.

    MediaPipe's gesture recognizer first; without it, the palm detector run by
    OpenCV's DNN module (core/hands_dnn, models/hands)."""
    det = _hand_detector()
    if det is None:
        try:
            from core import hands_dnn

            return _Coarse(hands_dnn.hand_regions(frame)) if hands_dnn.available() else []
        except Exception:
            return []
    import cv2
    import mediapipe as mp
    import numpy as np

    h, w = frame.shape[:2]
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    try:
        result = det.recognize(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    except Exception:
        return []
    out = []
    for lm in result.hand_landmarks or []:
        pts = np.array([[int(p.x * w), int(p.y * h)] for p in lm], dtype=np.int32)
        hull = cv2.convexHull(pts).reshape(-1, 2)
        c = hull.mean(axis=0)
        out.append((c + (hull - c) * 1.25).astype(np.int32))
    return out


def _remember_faces(boxes: list) -> list:
    """A face seen in the last second still counts when the detector misses one frame."""
    global _last_faces
    now = time.monotonic()
    with _last_lock:
        if boxes:
            _last_faces = (now, list(boxes))
            return boxes
        t, old = _last_faces
        return list(old) if now - t <= FACE_HOLD_S else []


def _blur_patch(roi):
    import cv2

    h, w = roi.shape[:2]
    small = cv2.resize(roi, (max(2, w // 8), max(2, h // 8)), interpolation=cv2.INTER_AREA)
    k = max(3, (min(small.shape[:2]) // 2) | 1)
    small = cv2.GaussianBlur(small, (k, k), 0)
    small = cv2.GaussianBlur(small, (k, k), 0)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def hide_faces(frame):
    """Blur every face (with hair and ears) in place; hands stay sharp. Raises if detection fails."""
    import cv2
    import numpy as np

    boxes = _remember_faces(face_boxes(frame))
    if not boxes:
        return frame
    h, w = frame.shape[:2]
    mask = np.zeros((h, w), np.float32)
    for x1, y1, x2, y2 in boxes:
        if x2 - x1 < 2 or y2 - y1 < 2:
            continue
        cv2.ellipse(mask, ((x1 + x2) // 2, (y1 + y2) // 2), ((x2 - x1) // 2, (y2 - y1) // 2), 0, 0, 360, 1.0, -1)
    if not mask.any():
        return frame
    ys, xs = np.nonzero(mask)
    x1, x2, y1, y2 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    sigma = max(2.0, 0.06 * max(x2 - x1, y2 - y1))
    pad = int(sigma * 3)
    x1, y1, x2, y2 = max(0, x1 - pad), max(0, y1 - pad), min(w, x2 + pad), min(h, y2 + pad)
    mask = cv2.GaussianBlur(mask, (0, 0), sigma)
    try:
        hands = hand_regions(frame)
    except Exception:
        hands = []
    if hands:
        keep = np.zeros((h, w), np.float32)
        for poly in hands:
            cv2.fillConvexPoly(keep, np.asarray(poly, np.int32).reshape(-1, 1, 2), 1.0)
        keep = cv2.GaussianBlur(keep, (0, 0), 2.0)
        if isinstance(hands, _Coarse):
            # Palm boxes are rough: one next to a face must not unblur the
            # face itself, so the middle of each face (eyes, nose, mouth)
            # stays blurred whatever such an outline overlaps.
            core = np.zeros((h, w), np.float32)
            for fx1, fy1, fx2, fy2 in boxes:
                if fx2 - fx1 >= 2 and fy2 - fy1 >= 2:
                    cv2.ellipse(core, ((fx1 + fx2) // 2, (fy1 + fy2) // 2),
                                (max(1, int((fx2 - fx1) * 0.35)), max(1, int((fy2 - fy1) * 0.4))),
                                0, 0, 360, 1.0, -1)
            keep = keep * (1.0 - core)
        mask = mask * (1.0 - keep)
    roi = frame[y1:y2, x1:x2]
    blurred = _blur_patch(roi)
    m = mask[y1:y2, x1:x2, None]
    frame[y1:y2, x1:x2] = (blurred * m + roi * (1.0 - m)).astype(frame.dtype)
    return frame


def camera_frame(frame):
    """The only door a webcam frame passes before it can go to a cloud model."""
    if settings()["camera_faces"] == "send":
        return frame
    try:
        return hide_faces(frame)
    except Exception as e:
        raise RuntimeError(f"faces could not be hidden, so the picture was not sent ({e})") from e


def settings() -> dict:
    try:
        from memory.config_manager import load_api_keys

        raw = load_api_keys().get("privacy")
    except Exception:
        raw = None
    out = {"camera_faces": "hide", "screen": "redact"}
    if isinstance(raw, dict):
        out.update({k: str(v).lower() for k, v in raw.items() if k in out})
    return out
