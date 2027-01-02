"""Continuous hand control in three modes.

hud       the pinch point moves the HUD reticle; a pinch opens the radial
          menu around the two pinched fingers and the menu stays there; the
          pinched hand moves onto a sector and letting go picks it
desktop   air mouse: the pinch point moves the cursor, letting go of a pinch
          clicks, and a pinch that moves first drags
inventor  a pinched hand turns the model, two hands zoom or, moving the same
          way together, slide it

On the Vortis screen two pinched hands size the document or the 3D part, and
two straight fingers held together scroll the document.

In every mode a quick sideways stroke of an unpinched hand flips the model
half a turn, and in the HUD a pointing index finger pushed toward the camera
cuts into the hologram (the section follows how far the hand comes in).
An open palm or a closed fist does nothing.

The mode follows the window in front (Inventor -> inventor, Vortis -> hud,
anything else -> desktop) until a voice command or the HUD menu pins one.
"""
from __future__ import annotations

import math
import platform
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from core import send_guard
from core.pinch import OneEuro, PinchMachine, load_config, squared

MODES = ("hud", "desktop", "inventor")
_WIN = platform.system() == "Windows"

MODE_BINDINGS = {
    "inventor": {
        "swipe_left": "none",
        "swipe_right": "none",
        "open_palm": "none",
        "victory": "none",
        "thumb_up": "none",
        "thumb_down": "none",
        "grab": "none",
        "closed_fist": "none",
        "pinch": "none",
        "spread": "none",
        "collapse": "none",
    },
    "hud": {"pinch": "none", "grab": "none", "closed_fist": "none",
            "swipe_left": "none", "swipe_right": "none", "swipe_up": "none", "swipe_down": "none"},
    "desktop": {
        "pinch": "none",
        "swipe_left": "none",
        "swipe_right": "none",
        "swipe_up": "none",
        "swipe_down": "none",
        "grab": "none",
        "i_love_you": "none",
        "thumb_down": "desk_close_tab",
        "thumb_up": "desk_close_yes",
    },
}

CLOSE_TAB_KEYS = (0x11, 0x57)
CONFIRM_MIN, CONFIRM_MAX = 0.6, 5.0
PINCH_HELD = 0.35         # the same as clay_hands: a pinch that is still being held
TWO_GRACE = 0.3           # a hand the camera loses for a moment has not let go
SCROLL_GAIN = 3.0         # screen heights of text per picture height of hand

DESKTOP_KEYS = {
    "desk_back": (0x12, 0x25),
    "desk_forward": (0x12, 0x27),
    "desk_switch": (0x12, 0x09),
    "desk_taskview": (0x5B, 0x09),
    "desk_desktop": (0x5B, 0x44),
    "desk_play": (0xB3,),
    "desk_vol_up": (0xAF,),
    "desk_vol_down": (0xAE,),
    "desk_mute": (0xAD,),
    "desk_shot": (0x5B, 0x10, 0x53),
    "desk_copy": (0x11, 0x43),
    "desk_paste": (0x11, 0x56),
}
DESKTOP_ACTIONS = tuple(DESKTOP_KEYS)
_EXTENDED = {0x25, 0x26, 0x27, 0x28, 0x5B}


INVENTOR_ACTIONS = ("inventor_undo", "inventor_redo", "inventor_fit", "inventor_iso",
                    "inventor_front", "inventor_top", "inventor_right")
INVENTOR_VIEWS = ("inventor_fit", "inventor_iso", "inventor_front", "inventor_top", "inventor_right")
DESKTOP_NAV = ("desk_back", "desk_forward", "desk_switch", "desk_taskview", "desk_desktop",
               "desk_vol_up", "desk_vol_down", "desk_mute")


def load_mode_bindings(path=None) -> dict:
    import json

    from core.gestures import BINDINGS_FILE, GESTURES, HAND_SAFE

    out = {m: dict(b) for m, b in MODE_BINDINGS.items()}
    try:
        saved = json.loads((path or BINDINGS_FILE).read_text(encoding="utf-8")).get("modes") or {}
    except (OSError, ValueError, AttributeError):
        return out
    for mode, table in saved.items():
        if mode not in MODES or not isinstance(table, dict):
            continue
        for gesture, action in table.items():
            if gesture in GESTURES and (action in HAND_SAFE or action in INVENTOR_VIEWS
                                        or action in DESKTOP_NAV):
                out.setdefault(mode, {})[gesture] = action
    return out


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pinch_amount(lm) -> float:
    if len(lm) < 21:
        return 0.0
    palm = _dist(lm[0], lm[9]) or 1e-6
    r = _dist(lm[4], lm[8]) / palm
    return max(0.0, min(1.0, (0.75 - r) / 0.55))


def to_unit(x: float, y: float) -> tuple[float, float]:
    ux = (x - 0.15) / 0.7
    uy = (y - 0.12) / 0.62
    return min(max(ux, 0.0), 1.0), min(max(uy, 0.0), 1.0)


def _extended(lm, tip: int, pip: int) -> bool:
    return _dist(lm[0], lm[tip]) > 1.15 * _dist(lm[0], lm[pip])


def _folded(lm, tip: int, pip: int) -> bool:
    return _dist(lm[0], lm[tip]) < 1.05 * _dist(lm[0], lm[pip])


def scroll_pose(lm) -> bool:
    if len(lm) < 21:
        return False
    palm = _dist(lm[0], lm[9]) or 1e-6
    return (_extended(lm, 8, 6) and _extended(lm, 12, 10) and _folded(lm, 16, 14)
            and _folded(lm, 20, 18) and _dist(lm[8], lm[12]) / palm < 0.35)


def both_pinched(hands: list, aspect: float = 1.0) -> bool:
    """Two hands that hold something: they size it, they do not size the window."""
    return len(hands) >= 2 and all(pinch_amount(squared(h[0], aspect)) > PINCH_HELD for h in hands[:2])


def right_pinch(lm) -> bool:
    if len(lm) < 21:
        return False
    palm = _dist(lm[0], lm[9]) or 1e-6
    return _dist(lm[4], lm[12]) / palm < 0.3 and _dist(lm[4], lm[8]) / palm > 0.5


def foreground_mode() -> Optional[str]:
    if not _WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        import psutil

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = psutil.Process(pid.value).name().lower()
    except Exception:
        return None
    if name.startswith("inventor"):
        return "inventor"
    if name.startswith(("python", "vortis")):
        return "hud"
    return "desktop"


def windows_in_play() -> list:
    """(process, title) of the window in front and of the window under the
    cursor, both lower-cased. Empty off Windows."""
    if not _WIN:
        return []
    import ctypes
    from ctypes import wintypes

    import psutil

    u = ctypes.windll.user32
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    u.WindowFromPoint.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetAncestor.restype = wintypes.HWND
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    out = []
    for hwnd in (u.GetForegroundWindow(), u.GetAncestor(u.WindowFromPoint(pt), 2)):
        if not hwnd:
            continue
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        title = ctypes.create_unicode_buffer(256)
        u.GetWindowTextW(hwnd, title, 256)
        out.append((psutil.Process(pid.value).name().lower(), title.value.lower()))
    return out


class Mouse:
    """The air mouse's hands on the real mouse. A left press or a right click
    is refused while sending is switched off and a messaging app is in front
    of the cursor or under it, and nothing reaches the real mouse in tests
    unless a `sink` takes it."""

    def __init__(self, probe: Optional[Callable[[], list]] = None,
                 sink: Optional[Callable[..., None]] = None):
        self.down = False
        self.refused = ""
        self._size: Optional[tuple[int, int]] = None
        self._probe = probe or windows_in_play
        self._sink = sink

    def _real(self, kind: str, *args) -> bool:
        if self._sink is not None:
            self._sink(kind, *args)
            return False
        return not send_guard.under_test()

    def blocked(self) -> str:
        try:
            seen = self._probe()
        except Exception:
            return "could not tell which app is under the hand, nothing was clicked"
        if not seen and _WIN and self._probe is windows_in_play:
            return "could not tell which app is under the hand, nothing was clicked"
        for process, title in seen:
            reason = send_guard.messaging_reason(process, title)
            if reason:
                return reason
        return ""

    def size(self) -> tuple[int, int]:
        if self._size is None:
            if _WIN:
                import ctypes

                u = ctypes.windll.user32
                self._size = (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
            else:
                import pyautogui

                self._size = tuple(pyautogui.size())
        return self._size

    def move(self, ux: float, uy: float) -> None:
        if not self._real("move", ux, uy):
            return
        w, h = self.size()
        x, y = int(ux * (w - 1)), int(uy * (h - 1))
        if _WIN:
            import ctypes

            ctypes.windll.user32.SetCursorPos(x, y)
        else:
            import pyautogui

            pyautogui.moveTo(x, y, _pause=False)

    def right_click(self) -> None:
        self.refused = self.blocked()
        if self.refused or not self._real("right_click"):
            return
        if _WIN:
            import ctypes

            u = ctypes.windll.user32
            u.mouse_event(0x0008, 0, 0, 0, 0)
            u.mouse_event(0x0010, 0, 0, 0, 0)
        else:
            import pyautogui

            pyautogui.rightClick(_pause=False)

    def wheel(self, amount: int) -> None:
        if not amount or not self._real("wheel", amount):
            return
        if _WIN:
            import ctypes

            ctypes.windll.user32.mouse_event(0x0800, 0, 0, amount, 0)
        else:
            import pyautogui

            pyautogui.scroll(int(amount / 120), _pause=False)

    def keys(self, codes: tuple) -> None:
        if tuple(codes) == DESKTOP_KEYS["desk_paste"] and self.blocked():
            return
        if not _WIN or not self._real("keys", codes):
            return
        import ctypes

        u = ctypes.windll.user32
        for vk in codes:
            u.keybd_event(vk, 0, 1 if vk in _EXTENDED else 0, 0)
        for vk in reversed(codes):
            u.keybd_event(vk, 0, (1 if vk in _EXTENDED else 0) | 2, 0)

    def press(self, down: bool) -> None:
        if down == self.down:
            return
        if down:
            self.refused = self.blocked()
            if self.refused:
                return
        self.down = down
        if not self._real("press", down):
            return
        if _WIN:
            import ctypes

            ctypes.windll.user32.mouse_event(0x0002 if down else 0x0004, 0, 0, 0, 0)
        else:
            import pyautogui

            (pyautogui.mouseDown if down else pyautogui.mouseUp)(_pause=False)


def front_window() -> Optional[tuple]:
    """(handle, process, title) of the window in front, or None."""
    from core import screenview

    exe, title, _pid, handle = screenview._foreground()
    return (handle, exe, title) if handle else None


def _say_on_hud(text: str) -> None:
    from core.hud_state import STATE

    STATE.toast(text)


@dataclass
class Router:
    hud: Optional[Callable[[dict], None]] = None
    inventor: Optional[Callable[[str, float, float], None]] = None
    shape: Optional[Callable[[dict], None]] = None
    model: Optional[Callable[[str, float, float], None]] = None
    model_open: Optional[Callable[[], bool]] = None
    text_scroll: Optional[Callable[[float], None]] = None   # two fingers on the Vortis screen
    two: Optional[Callable[[Optional[list]], None]] = None  # two pinched hands on the Vortis screen
    both: Optional[Callable[..., None]] = None      # core.clay_hands: two pinched hands on the modelling desk
    mouse: Optional[Mouse] = None
    mode: str = "hud"
    aspect: float = 1.0          # picture width / height, set by the gesture service
    sticky: bool = False
    air_mouse: bool = False
    front: Callable[[], Optional[tuple]] = staticmethod(front_window)
    _closing: Optional[tuple] = None
    pinch_on: float = 0.62
    _pinched: bool = False
    _end: str = ""
    _pm: PinchMachine = field(default_factory=lambda: PinchMachine(project=to_unit))
    _press_at: Optional[tuple] = None
    _press_h: tuple = (0.5, 0.5)
    _dragging: bool = False
    _grip: Optional[tuple] = None
    _spread: Optional[float] = None
    _middle: Optional[tuple] = None
    _two_t: Optional[float] = None
    _ox: OneEuro = field(default_factory=OneEuro)
    _oy: OneEuro = field(default_factory=OneEuro)
    _raw: Optional[tuple] = None
    _miss: int = 0
    _scroll: Optional[float] = None
    _stroke: list = field(default_factory=list)
    _stroke_t: float = 0.0
    _pair: Optional[tuple] = None
    _rclick: bool = False
    _fg_t: float = 0.0
    flip_window: float = 0.25
    flip_distance: float = 0.22
    flip_cooldown: float = 0.9
    flip_turn: float = 0.625
    _swing: list = field(default_factory=list)
    _flip_t: float = -1e9
    _flips: int = 0
    _flip_dir: int = 0
    _poke0: Optional[float] = None
    bindings: dict = field(default_factory=lambda: {m: dict(b) for m, b in MODE_BINDINGS.items()})
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def set_mode(self, mode: str, sticky: bool = True) -> None:
        if mode not in MODES:
            raise ValueError(mode)
        with self._lock:
            self.sticky = sticky
            self._switch(mode)

    def release(self) -> None:
        with self._lock:
            self.sticky = False

    def _switch(self, mode: str) -> None:
        if mode == self.mode:
            return
        if self.mouse and self.mouse.down:
            self.mouse.press(False)
        self.mode = mode
        self._grip, self._spread, self._middle, self._pinched = None, None, None, False
        self._scroll = None
        self._reset_orbit()
        self._pm.reset()
        self._press_at, self._dragging = None, False

    def binding(self, gesture: str, default: str) -> str:
        return self.bindings.get(self.mode, {}).get(gesture, default)

    def _follow_foreground(self, now: float) -> None:
        if self.sticky or now - self._fg_t < 0.5:
            return
        self._fg_t = now
        fg = foreground_mode()
        if fg == "inventor" and self.both and getattr(self.both, "is_open", bool)():
            fg = "hud"            # the desk is open: the hands shape it while Inventor follows
        if fg:
            self._switch(fg)

    def feed(self, hands: list, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._follow_foreground(now)
            if self.both:
                self.both(hands if self.mode == "hud" else [], now)
            self._two_hands(hands, now)
            if not hands:
                out = self._pm.lost(now)
                if out.event == "hold":
                    self._send(out, None, 0.0, None, self.mode == "hud")
                else:
                    self._lost(out)
                return
            hand = hands[0]
            points = hand[0]
            out = self._pm.update(points, hand[1] if len(hand) > 1 else "None",
                                  hand[2] if len(hand) > 2 else 0.0, now,
                                  hand[3] if len(hand) > 3 else "", len(hands), self.aspect)
            shape = squared(points, self.aspect)
            self._pinched = out.down
            flip = self._flip(points, now) if len(hands) == 1 else 0
            poke = self._poke(shape) if self.mode == "hud" and len(hands) == 1 else None
            self._send(out, points, pinch_amount(shape), poke, self.mode == "hud" and len(hands) == 1)
            if flip:
                self._turn(flip)
            if self.mode == "hud" and len(hands) == 1:
                self._read_on(points, shape)
            else:
                self._scroll = self._scroll if self.mode == "desktop" else None
            if self.mode == "desktop":
                self._desktop(out, points, shape)
            elif self.mode == "inventor":
                if self.inventor and not (self.shape and self._drawing(hands, now)):
                    self._move(hands, now, self.inventor)
            elif self.holds_model():
                self._move(hands, now, self.model)

    def _send(self, out, points, pinch: float, poke: Optional[float], on: bool) -> None:
        if out.event == "press":
            self._end = ""
        elif out.event in ("release", "cancel"):
            self._end = out.event
        if not self.hud:
            return
        self.hud({"points": None if points is None else [[round(p[0], 4), round(p[1], 4)] for p in points],
                  "pinch": round(pinch, 2), "mode": self.mode, "aspect": round(self.aspect, 4),
                  "pointer": {"x": round(out.x, 4), "y": round(out.y, 4), "down": out.down,
                              "end": self._end, "cancel": out.event == "cancel",
                              "poke": poke, "flip": self._flips, "flip_dir": self._flip_dir,
                              "on": on}})

    def _two_hands(self, hands: list, now: float) -> None:
        """Where the two pinched hands are, for the screen to size a document or a part by."""
        if not self.two:
            return
        if self.mode == "hud" and len(hands) >= 2:
            held = [pinch_amount(squared(h[0], self.aspect)) for h in hands[:2]]
            if min(held) > (self.pinch_on if self._two_t is None else PINCH_HELD):
                self._two_t = now
                at = sorted(((h[0][4][0] + h[0][8][0]) / 2, (h[0][4][1] + h[0][8][1]) / 2) for h in hands[:2])
                self.two([round(c, 4) for p in at for c in to_unit(*p)])
                return
        if self._two_t is not None and (self.mode != "hud" or len(hands) >= 2 or now - self._two_t > TWO_GRACE):
            self._two_t = None
            self.two(None)

    def _read_on(self, points: list, shape: list) -> None:
        """Two straight fingers held together, moved up or down: the text follows them."""
        if not self.text_scroll or self._pinched or not scroll_pose(shape):
            self._scroll = None
            return
        y = points[9][1]
        if self._scroll is None:
            self._scroll = y
        elif abs(y - self._scroll) > 0.004:
            self.text_scroll((self._scroll - y) * SCROLL_GAIN)
            self._scroll = y

    def scrolling(self) -> bool:
        """The two fingers are scrolling now, so they are not the V sign."""
        return self._scroll is not None

    def _flip(self, points, now: float) -> int:
        """A quick sideways stroke of an unpinched hand: +1 right, -1 left."""
        if self._pinched or len(points) < 21:
            self._swing.clear()
            return 0
        c = points[9]
        self._swing.append((now, c[0], c[1]))
        while self._swing and now - self._swing[0][0] > self.flip_window:
            self._swing.pop(0)
        if now - self._flip_t < self.flip_cooldown or len(self._swing) < 3:
            return 0
        _, x0, y0 = self._swing[0]
        dx, dy = c[0] - x0, c[1] - y0
        if abs(dx) < self.flip_distance or abs(dx) < 2 * abs(dy):
            return 0
        self._swing.clear()
        self._flip_t = now
        self._flips += 1
        self._flip_dir = 1 if dx > 0 else -1
        return self._flip_dir

    def _turn(self, direction: int) -> None:
        if self.mode == "inventor" and self.inventor:
            self.inventor("orbit", direction * self.flip_turn, 0.0)

    def _poke(self, points) -> Optional[float]:
        """Index finger pointing, the other fingers folded: how far the hand
        came toward the camera since the finger went out, 0 to 1."""
        if (self._pinched or len(points) < 21 or not _extended(points, 8, 6)
                or not (_folded(points, 12, 10) and _folded(points, 16, 14) and _folded(points, 20, 18))):
            self._poke0 = None
            return None
        size = _dist(points[0], points[9]) or 1e-6
        if self._poke0 is None:
            self._poke0 = size
            return 0.0
        return round(min(1.0, max(0.0, (size / self._poke0 - 1.0) / 0.5)), 3)

    def lost(self) -> None:
        """The camera stopped or stalled: let go of everything the hand held."""
        with self._lock:
            if self.both:
                self.both.release()
            if self.two and self._two_t is not None:
                self._two_t = None
                self.two(None)
            self._lost(self._pm.lost(time.monotonic(), hard=True))

    def _lost(self, out) -> None:
        self._swing.clear()
        self._poke0 = None
        self._scroll = None
        self._end_stroke()
        self._end_pair()
        self._pinched = False
        self._grip, self._spread, self._middle = None, None, None
        self._reset_orbit()
        self._pm.reset()
        if out.event == "cancel":
            self._end = "cancel"
        self._end_press()
        if self.hud:
            self.hud({"points": None, "pinch": 0.0, "mode": self.mode,
                      "pointer": {"x": 0.5, "y": 0.5, "down": False, "end": self._end,
                                  "cancel": out.event == "cancel", "poke": None,
                                  "flip": self._flips, "flip_dir": self._flip_dir, "on": False}})

    def _end_press(self) -> None:
        if self.mouse and self.mouse.down:
            self.mouse.press(False)
        self._press_at, self._dragging = None, False

    def _desktop(self, out, points: list, shape: Optional[list] = None) -> None:
        if not self.mouse or not self.air_mouse:
            return
        shape = shape or points
        if scroll_pose(shape):
            self._end_press()
            y = points[9][1]
            if self._scroll is not None and abs(y - self._scroll) > 0.004:
                self.mouse.wheel(int((self._scroll - y) * 3000))
            self._scroll = y
            return
        self._scroll = None
        m, ev = self.mouse, out.event
        if ev == "press":
            self._press_at, self._press_h, self._dragging = (out.x, out.y), (out.hx, out.hy), False
            m.move(out.x, out.y)
        elif ev == "hold" and self._press_at:
            if self._dragging:
                m.move(out.x, out.y)
            elif math.hypot(out.hx - self._press_h[0], out.hy - self._press_h[1]) > self._pm.cfg.drag_distance:
                m.move(*self._press_at)
                m.press(True)
                self._dragging = True
                m.move(out.x, out.y)
        elif ev == "release" and self._press_at:
            if self._dragging:
                m.move(out.x, out.y)
                m.press(False)
            else:
                m.move(*self._press_at)
                m.press(True)
                m.press(False)
            self._press_at, self._dragging = None, False
        elif ev == "cancel":
            self._end_press()
        elif not out.down:
            m.move(out.x, out.y)
        side = right_pinch(shape)
        if side and not self._rclick:
            m.right_click()
        self._rclick = side

    def desktop_action(self, name: str) -> bool:
        if name in ("desk_close_tab", "desk_close_yes"):
            return self._close_tab(name == "desk_close_yes")
        self._closing = None
        codes = DESKTOP_KEYS.get(name)
        if not codes or not self.mouse or self.mode != "desktop":
            return False
        self.mouse.keys(codes)
        return True

    def _close_tab(self, confirmed: bool, now: Optional[float] = None) -> bool:
        """Ctrl+W in two steps: thumb down asks, thumb up confirms. Only with the
        air mouse on, and only if the same window is still in front."""
        now = time.monotonic() if now is None else now
        pending, self._closing = self._closing, None
        if not self.mouse or self.mode != "desktop" or not self.air_mouse:
            return False
        window = self.front()
        if not window:
            return False
        if send_guard.messaging_reason(window[1], window[2]):
            _say_on_hud("Ne zatvaram karticu u aplikaciji za poruke")
            return False
        if not confirmed:
            self._closing = (window, now)
            _say_on_hud("Zatvoriti karticu? Palac gore za potvrdu")
            return False
        if not pending or pending[0] != window:
            return False
        if not CONFIRM_MIN <= now - pending[1] <= CONFIRM_MAX:
            return False
        self.mouse.keys(CLOSE_TAB_KEYS)
        _say_on_hud("Kartica zatvorena")
        return True

    def _end_stroke(self) -> None:
        pts, self._stroke = self._stroke, []
        if self.shape and len(pts) >= 18:
            from core import airshape

            found = airshape.classify(pts)
            if found:
                self.shape(found)

    def _end_pair(self) -> None:
        pair, self._pair = self._pair, None
        if pair and self.shape:
            from core import airshape

            found = airshape.from_hands(pair[1], pair[2], pair[0])
            if found:
                self.shape(found)

    def _draw(self, hands: list, now: float) -> bool:
        hands = [(squared(h[0], self.aspect), h[1]) for h in hands]
        if len(hands) >= 2:
            a, b = hands[0], hands[1]
            both_pinch = pinch_amount(a[0]) > self.pinch_on and pinch_amount(b[0]) > self.pinch_on
            both_point = a[1] == "Pointing_Up" and b[1] == "Pointing_Up"
            if both_pinch or both_point:
                self._stroke = []
                self._pair = ("box" if both_pinch else "circle", a[0][8][:2], b[0][8][:2])
                return True
            self._end_pair()
            return False
        self._end_pair()
        points, label = hands[0][0], hands[0][1]
        if label == "Pointing_Up" and not self._pinched:
            tip = points[8]
            self._stroke.append((tip[0], tip[1]))
            self._stroke_t = now
            del self._stroke[:-400]
            return True
        if self._stroke and now - self._stroke_t > 0.35:
            self._end_stroke()
        return bool(self._stroke)

    def _reset_orbit(self) -> None:
        self._ox.reset()
        self._oy.reset()
        self._raw = None
        self._miss = 0

    def holds_model(self) -> bool:
        return bool(self.mode == "hud" and self.model and self.model_open and self.model_open())

    def _drawing(self, hands: list, now: float) -> bool:
        if not self._draw(hands, now):
            return False
        self._grip, self._spread, self._middle = None, None, None
        self._reset_orbit()
        return True

    def _move(self, hands: list, now: float, send: Callable[[str, float, float], None]) -> None:
        if len(hands) >= 2:
            self._grip = None
            self._reset_orbit()
            d = _dist(*(squared([h[0][9]], self.aspect)[0] for h in hands[:2]))
            mid = tuple((hands[0][0][9][i] + hands[1][0][9][i]) / 2 for i in (0, 1))
            if self._spread is None or self._middle is None:
                self._spread, self._middle = d, mid
                return
            grown, dx, dy = d - self._spread, mid[0] - self._middle[0], mid[1] - self._middle[1]
            if abs(grown) > 0.006 and abs(grown) >= math.hypot(dx, dy):
                send("zoom", grown * 4.0, 0.0)
            elif 0.006 < math.hypot(dx, dy) < 0.12:
                send("pan", dx, dy)
            elif abs(grown) <= 0.006 and math.hypot(dx, dy) <= 0.006:
                return
            self._spread, self._middle = d, mid
            return
        self._spread = self._middle = None
        points = hands[0][0]
        palm = points[9]
        op = "orbit" if self._pinched else None
        if op is None:
            if self._grip is not None and self._miss < 2:
                self._miss += 1
                op = self._grip[0]
            else:
                self._grip = None
                self._reset_orbit()
                return
        else:
            self._miss = 0
        jump = self._raw is not None and (abs(palm[0] - self._raw[0])
                                          + abs(palm[1] - self._raw[1])) > 0.12
        self._raw = (palm[0], palm[1])
        if jump or not self._grip or self._grip[0] != op:
            self._ox.reset()
            self._oy.reset()
            self._grip = (op, self._ox(palm[0], now), self._oy(palm[1], now))
            return
        x, y = self._ox(palm[0], now), self._oy(palm[1], now)
        dx, dy = x - self._grip[1], y - self._grip[2]
        if abs(dx) + abs(dy) > 0.003:
            send(op, dx, dy)
            self._grip = (op, x, y)


_ROUTER: Optional[Router] = None


def router() -> Router:
    global _ROUTER
    if _ROUTER is None:
        _ROUTER = Router(mouse=Mouse(), bindings=load_mode_bindings())
    return _ROUTER


_hands: Optional[Callable[[bool], None]] = None


def on_hands(fn: Optional[Callable[[bool], None]]) -> None:
    global _hands
    _hands = fn


def hands(on: bool = True) -> bool:
    if _hands is None:
        return False
    try:
        _hands(on)
    except Exception as e:
        print(f"[Gestures] {'on' if on else 'off'}: {e}")
        return False
    return True


def set_mode(mode: str, sticky: bool = True) -> str:
    r = router()
    hands(True)
    if mode == "auto":
        r.release()
        return r.mode
    r.set_mode(mode, sticky)
    return r.mode
