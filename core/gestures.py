"""Hand gestures from tracked landmarks: held poses, swipes, pinch, grab,
repulsor push and two-hand spread or collapse."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

GESTURES = (
    "open_palm", "closed_fist", "grab", "repulsor", "spread", "collapse",
    "thumb_up", "thumb_down", "victory", "pointing_up", "i_love_you",
    "swipe_left", "swipe_right", "swipe_up", "swipe_down", "pinch",
)

ACTIONS = (
    "toggle_listen", "stop", "confirm", "cancel", "toggle_pointer", "click",
    "fullscreen", "expand", "dismiss", "send_to_tv", "none",
)

DEFAULT_BINDINGS = {
    "open_palm": "toggle_listen",
    "closed_fist": "stop",
    "grab": "expand",
    "repulsor": "send_to_tv",
    "spread": "fullscreen",
    "collapse": "dismiss",
    "thumb_up": "confirm",
    "thumb_down": "cancel",
    "victory": "toggle_pointer",
    "pointing_up": "none",
    "i_love_you": "none",
    "swipe_left": "dismiss",
    "swipe_right": "expand",
    "swipe_up": "send_to_tv",
    "swipe_down": "dismiss",
    "pinch": "click",
}

CANNED = {
    "Open_Palm": "open_palm",
    "Closed_Fist": "closed_fist",
    "Pointing_Up": "pointing_up",
    "Thumb_Up": "thumb_up",
    "Thumb_Down": "thumb_down",
    "Victory": "victory",
    "ILoveYou": "i_love_you",
}

BINDINGS_FILE = Path.home() / ".vortis" / "gestures.json"


def load_bindings(path: Path = BINDINGS_FILE) -> dict:
    out = dict(DEFAULT_BINDINGS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for gesture, action in (saved or {}).items():
        if gesture in out and action in ACTIONS:
            out[gesture] = action
    return out


@dataclass
class Options:
    hold_ms: float = 450
    min_score: float = 0.55
    cooldown_ms: float = 900
    swipe_distance: float = 0.28
    swipe_window_ms: float = 450
    pinch_ratio: float = 0.35
    grace_ms: float = 300
    grab_window_ms: float = 700
    push_growth: float = 1.35
    two_hand_distance: float = 0.2


@dataclass
class Frame:
    t: float
    label: str
    score: float
    landmarks: list
    hand: str = ""
    second: Optional[list] = None


@dataclass
class Event:
    gesture: str
    score: float
    t: float
    hand: str = ""


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def palm_center(lm) -> tuple:
    idx = (0, 5, 9, 13, 17)
    return (sum(lm[i][0] for i in idx) / 5, sum(lm[i][1] for i in idx) / 5)


def is_pinching(lm, ratio: float = Options.pinch_ratio) -> bool:
    if len(lm) < 21:
        return False
    palm = _dist(lm[0], lm[9]) or 1e-6
    return _dist(lm[4], lm[8]) / palm < ratio


@dataclass
class Interpreter:
    opts: Options = field(default_factory=Options)
    pose_label: str = ""
    pose_since: float = 0.0
    pose_fired: bool = False
    last_confident: float = -math.inf
    last_event: float = -math.inf
    last_open: float = -math.inf
    pinched: bool = False
    track: list = field(default_factory=list)
    pair: list = field(default_factory=list)

    def push(self, f: Frame) -> Optional[Event]:
        o = self.opts
        if len(f.landmarks) < 21:
            self.pose_label, self.track, self.pair, self.pinched = "", [], [], False
            return None
        cooling = f.t - self.last_event < o.cooldown_ms
        confident = f.score >= o.min_score
        is_open = confident and f.label == "Open_Palm"
        if is_open:
            self.last_open = f.t

        if f.second and len(f.second) >= 21:
            d = _dist(palm_center(f.landmarks), palm_center(f.second))
            self.pair.append((f.t, d))
            while self.pair and f.t - self.pair[0][0] > 2 * o.swipe_window_ms:
                self.pair.pop(0)
            delta = d - self.pair[0][1]
            if not cooling and len(self.pair) >= 3 and abs(delta) > o.two_hand_distance:
                self.pair, self.track, self.pose_fired = [], [], True
                return self._emit("spread" if delta > 0 else "collapse", 1.0, f)
            return None
        self.pair = []

        c = palm_center(f.landmarks)
        size = _dist(f.landmarks[0], f.landmarks[9])
        self.track.append((f.t, c, size, is_open))
        while self.track and f.t - self.track[0][0] > o.swipe_window_ms:
            self.track.pop(0)
        if not cooling and is_open and len(self.track) >= 3:
            _, p0, s0, open0 = self.track[0]
            if open0 and size / (s0 or 1e-6) > o.push_growth and _dist(p0, c) < o.swipe_distance:
                self.track, self.pose_fired = [], True
                return self._emit("repulsor", f.score, f)
        if not cooling and len(self.track) >= 3:
            p0 = self.track[0][1]
            dx, dy = c[0] - p0[0], c[1] - p0[1]
            ax, ay = abs(dx), abs(dy)
            swipe = None
            if ax > o.swipe_distance and ax > 2 * ay:
                swipe = "swipe_right" if dx > 0 else "swipe_left"
            elif ay > o.swipe_distance and ay > 2 * ax:
                swipe = "swipe_down" if dy > 0 else "swipe_up"
            if swipe:
                self.track, self.pose_fired = [], True
                return self._emit(swipe, 1.0, f)

        pinching = is_pinching(f.landmarks, o.pinch_ratio)
        if pinching and not self.pinched:
            self.pinched = True
            if not cooling:
                return self._emit("pinch", 1.0, f)
        elif not pinching:
            self.pinched = False

        label = f.label if f.score >= o.min_score else "None"
        if label != "None":
            self.last_confident = f.t
        elif self.pose_label and f.t - self.last_confident < o.grace_ms:
            label = self.pose_label
        if label != self.pose_label:
            was_open = self.pose_label == "Open_Palm"
            self.pose_label, self.pose_since, self.pose_fired = label, f.t, False
            if (label == "Closed_Fist" and not cooling
                    and (was_open or f.t - self.last_open < o.grab_window_ms)):
                self.pose_fired = True
                return self._emit("grab", f.score, f)
            return None
        name = CANNED.get(label)
        if not name or self.pose_fired or cooling:
            return None
        if f.t - self.pose_since >= o.hold_ms:
            self.pose_fired = True
            return self._emit(name, f.score, f)
        return None

    def _emit(self, gesture: str, score: float, f: Frame) -> Event:
        self.last_event = f.t
        return Event(gesture, score, f.t, f.hand)
