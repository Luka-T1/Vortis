from __future__ import annotations

import io
import re
import sys
import threading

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


def hide_faces(frame):
    import cv2

    for x1, y1, x2, y2 in face_boxes(frame):
        roi = frame[y1:y2, x1:x2]
        if roi.size:
            small = cv2.resize(roi, (max(1, (x2 - x1) // 16), max(1, (y2 - y1) // 16)))
            frame[y1:y2, x1:x2] = cv2.resize(small, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST)
    return frame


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
