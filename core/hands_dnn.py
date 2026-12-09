"""
core/hands_dnn.py - where the hands are in a camera frame, without MediaPipe.

The privacy face blur keeps hands sharp (core/privacy.hide_faces). Its first
choice is MediaPipe's gesture recognizer; when MediaPipe or its model is not on
the machine this is the fallback: the MediaPipe palm detector as an ONNX model
(models/hands/, from the OpenCV Model Zoo, Apache-2.0), run by OpenCV's own DNN
module - OpenCV is already a dependency, nothing else is needed.

    palms(frame)         [(score, (x1, y1, x2, y2), landmarks 7x2)] in pixels
    hand_regions(frame)  convex outlines (Nx2 int arrays) of the hands

A palm box covers the palm only. The region kept sharp is that box grown
toward the fingers (wrist -> middle finger direction from the detector's own
keypoints) - deliberately modest: a region too large would leave part of a
face next to the hand unblurred.

Runs on the frame in memory; nothing is written anywhere.

Pre- and post-processing follow the Model Zoo's mp_palmdet.py (Apache-2.0).
"""
from __future__ import annotations

import threading
from pathlib import Path

MODEL = Path(__file__).resolve().parents[1] / "models" / "hands" / "palm_detection_mediapipe_2023feb.onnx"
INPUT = 192
SCORE = 0.6           # palm confidence needed
NMS = 0.3
MAX_HANDS = 4

_net = None
_lock = threading.Lock()
_anchors = None


def available() -> bool:
    return MODEL.exists()


def _anchor_grid():
    """MediaPipe's SSD anchors for the 192x192 palm model (fixed anchor size,
    so only centres): strides 8, 16, 16, 16, two anchors per layer, merged by
    stride - 24x24x2 + 12x12x6 = 2016, in the model's own order."""
    import numpy as np

    global _anchors
    if _anchors is None:
        out = []
        for stride, per_cell in ((8, 2), (16, 6)):
            size = INPUT // stride
            for y in range(size):
                for x in range(size):
                    out.extend([((x + 0.5) / size, (y + 0.5) / size)] * per_cell)
        _anchors = np.asarray(out, dtype=np.float32)
    return _anchors


def _model():
    global _net
    with _lock:
        if _net is None:
            try:
                import cv2

                if not MODEL.exists():
                    raise FileNotFoundError(str(MODEL))
                _net = cv2.dnn.readNet(str(MODEL))
            except Exception as exc:
                print(f"[hands_dnn] palm model unavailable: {type(exc).__name__}: {exc}")
                _net = False
        return _net or None


def _prepare(frame):
    """Letterbox to 192x192 keeping the aspect ratio. -> (blob NHWC, pad in
    original pixels (left, top), scale = the longer side)."""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    ratio = min(INPUT / h, INPUT / w)
    rh, rw = max(1, int(h * ratio)), max(1, int(w * ratio))
    img = cv2.resize(frame, (rw, rh))
    left, top = (INPUT - rw) // 2, (INPUT - rh) // 2
    img = cv2.copyMakeBorder(img, top, INPUT - rh - top, left, INPUT - rw - left,
                             cv2.BORDER_CONSTANT, value=(0, 0, 0))
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    pad = np.array([left / ratio, top / ratio], dtype=np.float32)
    return img[np.newaxis], pad, float(max(h, w))


def decode(regress, scores, pad, scale, score_min: float = SCORE):
    """Model outputs -> [(score, (x1, y1, x2, y2), landmarks 7x2)], pixels."""
    import cv2
    import numpy as np

    anchors = _anchor_grid()
    s = 1.0 / (1.0 + np.exp(-np.clip(scores.reshape(-1).astype(np.float64), -80, 80)))
    reg = regress.reshape(-1, 18)
    cxy = reg[:, 0:2] / INPUT + anchors
    wh = reg[:, 2:4] / INPUT
    xy1 = (cxy - wh / 2) * scale - pad
    xy2 = (cxy + wh / 2) * scale - pad
    marks = (reg[:, 4:].reshape(-1, 7, 2) / INPUT + anchors[:, None, :]) * scale - pad
    idx = np.nonzero(s >= score_min)[0]
    if not len(idx):
        return []
    rects = [[float(xy1[i, 0]), float(xy1[i, 1]), float(xy2[i, 0] - xy1[i, 0]), float(xy2[i, 1] - xy1[i, 1])]
             for i in idx]
    keep = cv2.dnn.NMSBoxes(rects, [float(s[i]) for i in idx], score_min, NMS)
    keep = np.asarray(keep).reshape(-1)[:MAX_HANDS]
    out = []
    for k in keep:
        i = idx[int(k)]
        out.append((float(s[i]), (float(xy1[i, 0]), float(xy1[i, 1]), float(xy2[i, 0]), float(xy2[i, 1])),
                    marks[i]))
    return out


def palms(frame) -> list:
    """Palms in a BGR frame; [] when the model is missing or anything fails."""
    net = _model()
    if net is None or frame is None:
        return []
    try:
        blob, pad, scale = _prepare(frame)
        with _lock:
            net.setInput(blob)
            regress, scores = net.forward(net.getUnconnectedOutLayersNames())
        return decode(regress, scores, pad, scale)
    except Exception as exc:
        print(f"[hands_dnn] detection failed: {type(exc).__name__}: {exc}")
        return []


def region(box, marks):
    """The outline kept sharp for one palm: its box, grown a little and
    stretched toward the fingers (keypoint 0 wrist -> 2 middle finger base)."""
    import numpy as np

    x1, y1, x2, y2 = box
    c = np.array([(x1 + x2) / 2, (y1 + y2) / 2], dtype=np.float32)
    size = max(x2 - x1, y2 - y1)
    d = np.asarray(marks[2], np.float32) - np.asarray(marks[0], np.float32)
    n = float(np.hypot(*d))
    d = d / n if n > 1e-3 else np.array([0.0, -1.0], np.float32)
    side = np.array([-d[1], d[0]], np.float32)
    half_w = 0.65 * size
    back, front = 0.6 * size, 1.25 * size          # wrist side, finger side
    pts = [c - d * back - side * half_w, c - d * back + side * half_w,
           c + d * front + side * half_w, c + d * front - side * half_w]
    return np.asarray(pts).astype(np.int32)


def hand_regions(frame) -> list:
    """Convex outlines (Nx2 int arrays, pixels) of the hands in a BGR frame."""
    return [region(box, marks) for _score, box, marks in palms(frame)]
