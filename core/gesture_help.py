from __future__ import annotations

import html

from core.charts import PALETTE, TEXT

GESTURE = {
    "open_palm": ("✋", "Open palm"),
    "closed_fist": ("✊", "Closed fist"),
    "grab": ("🤲", "Grab (open then close the hand)"),
    "repulsor": ("🫸", "Push the palm at the screen"),
    "spread": ("↔️", "Two hands moving apart"),
    "collapse": ("🙏", "Two hands coming together"),
    "thumb_up": ("👍", "Thumb up"),
    "thumb_down": ("👎", "Thumb down"),
    "victory": ("✌️", "Victory sign"),
    "pointing_up": ("☝️", "Index finger up"),
    "i_love_you": ("🤟", "Rock sign"),
    "swipe_left": ("⬅️", "Open hand swipes left"),
    "swipe_right": ("➡️", "Open hand swipes right"),
    "swipe_up": ("⬆️", "Open hand swipes up"),
    "swipe_down": ("⬇️", "Open hand swipes down"),
    "pinch": ("🤏", "Pinch"),
}

ACTION = {
    "toggle_listen": "Wake Jarvis or stop it listening",
    "stop": "Stop Jarvis talking",
    "confirm": "Confirm what is on the screen",
    "cancel": "Cancel what is on the screen",
    "toggle_pointer": "Air mouse on or off",
    "click": "Click",
    "fullscreen": "Make the panel full screen",
    "expand": "Open or enlarge the panel",
    "dismiss": "Close the panel",
    "send_to_tv": "Send to the TV",
    "desk_back": "Back (Alt+Left)",
    "desk_forward": "Forward (Alt+Right)",
    "desk_switch": "Switch window (Alt+Tab)",
    "desk_taskview": "All windows (Win+Tab)",
    "desk_desktop": "Show the desktop (Win+D)",
    "desk_play": "Play or pause media",
    "desk_vol_up": "Volume up",
    "desk_vol_down": "Volume down",
    "desk_mute": "Mute",
    "desk_shot": "Screenshot",
    "desk_copy": "Copy",
    "desk_paste": "Paste",
    "inventor_undo": "Undo",
    "inventor_redo": "Redo",
    "inventor_fit": "Zoom to fit the model",
    "inventor_iso": "Isometric view",
    "inventor_front": "Front view",
    "inventor_top": "Top view",
    "inventor_right": "Right view",
}

CONTINUOUS = {
    "desktop": [
        ("☝️", "Move your index finger", "The cursor follows it. Turn this on with ✌️ first."),
        ("🤏", "Pinch thumb and index", "Left click. Keep pinching and move to drag."),
        ("🤏", "Pinch thumb and middle finger", "Right click."),
        ("✌️", "Two fingers together, move up or down", "Scroll."),
    ],
    "hud": [
        ("☝️", "Move your index finger", "The reticle follows it."),
        ("🤏", "Pinch and release over a sector", "Opens the radial menu and picks."),
    ],
    "inventor": [
        ("✊", "Closed fist and move", "Orbit the model."),
        ("🤏", "Pinch and move", "Pan."),
        ("🙌", "Both hands apart or together", "Zoom."),
        ("☝️", "One finger draws a shape", "Jarvis recognises the line, circle or rectangle."),
        ("🤏🤏", "Both hands pinching, then spread", "Draws a rectangle."),
        ("☝️☝️", "Both index fingers, then spread", "Draws a circle."),
    ],
}

TITLE = {"desktop": "Air mouse (desktop)", "hud": "Jarvis screen", "inventor": "Inventor"}


_shown = False


def show(once: bool = False) -> bool:
    global _shown
    if once and _shown:
        return False
    from core import gesture_modes
    from core.gestures import load_bindings
    from gui import web_hud

    r = gesture_modes.router()
    web_hud.show_doc("Gestures", tag="GESTURES", html=page(r.mode, r.bindings.get(r.mode, {}),
                                                          load_bindings(), r.air_mouse))
    _shown = True
    return True


def rows(mode: str, bindings: dict, general: dict) -> list[tuple[str, str, str]]:
    out = []
    for gesture, (icon, name) in GESTURE.items():
        action = bindings.get(gesture) or general.get(gesture) or "none"
        if action == "none" or gesture == "pinch":
            continue
        out.append((icon, name, ACTION.get(action, action)))
    return out


def page(mode: str, bindings: dict, general: dict, air_mouse: bool) -> str:
    def card(icon, name, text, color):
        return (f'<div style="display:flex;gap:12px;align-items:center;padding:8px 10px;'
                f'border-left:3px solid {color};background:rgba(0,212,255,.05);border-radius:4px">'
                f'<div style="font-size:30px;width:44px;text-align:center">{icon}</div>'
                f'<div><div style="font-weight:600">{html.escape(name)}</div>'
                f'<div style="opacity:.75;font-size:13px">{html.escape(text)}</div></div></div>')

    def block(title, items, color):
        grid = "".join(card(i, n, t, color) for i, n, t in items)
        return (f'<div style="margin:14px 0 6px;letter-spacing:.1em;color:{color};font-weight:700">'
                f'{html.escape(title)}</div><div style="display:grid;gap:8px;'
                f'grid-template-columns:repeat(auto-fill,minmax(260px,1fr))">{grid}</div>')

    state = "ON" if air_mouse else "OFF (show ✌️ to turn it on)"
    head = (f'<div style="color:{TEXT}"><div style="font-size:15px">Now: <b>{html.escape(TITLE.get(mode, mode))}</b>'
            f' · air mouse <b>{state}</b></div>')
    body = block("HOLD OR MOVE", [(i, n, t) for i, n, t in CONTINUOUS.get(mode, [])], PALETTE[1])
    body += block("SHORT GESTURES", rows(mode, bindings, general), PALETTE[0])
    foot = ('<div style="margin-top:14px;opacity:.7;font-size:12px">Say "hands on desktop", "hands on Inventor" '
            'or "hands on the screen" to switch. A voice command always wins over a gesture.</div></div>')
    return head + body + foot
