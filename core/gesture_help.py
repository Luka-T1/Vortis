from __future__ import annotations

import html
import threading
from pathlib import Path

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
    "window_big": "Full screen",
    "window_small": "Back to the window",
    "desk_back": "Back (Alt+Left)",
    "desk_forward": "Forward (Alt+Right)",
    "desk_switch": "Switch window (Alt+Tab)",
    "desk_close_tab": "Close tab: ask (air mouse on)",
    "desk_close_yes": "Confirm closing the tab (Ctrl+W)",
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
        ("🤏", "Pinch thumb and index", "Let go to click. Move before letting go to drag."),
        ("🤏", "Pinch thumb and middle finger", "Right click."),
        ("✌️", "Two fingers together, move up or down", "Scroll."),
    ],
    "hud": [
        ("☝️", "Move your index finger", "The reticle follows it."),
        ("🤏", "Pinch and move", "The round menu opens around your two pinched fingers and stays there. Move the pinched hand onto an item."),
        ("🤏", "Let the fingers go", "The highlighted item is chosen. Letting go anywhere else keeps the menu open; pinch in its centre to close it."),
        ("🤏", "Pinch on the hologram and move", "Turns the part."),
        ("☝️", "Point at the hologram and push the hand in", "Cuts into the part; the deeper the hand, the deeper the cut."),
        ("💨", "Quick sideways stroke", "Flips the part half a turn."),
        ("🤏", "Pinch on a document and move", "Moves it."),
        ("🤏🤏", "Both hands pinching, then apart or together", "Makes the document or the 3D part bigger or smaller."),
        ("✌️", "Two fingers together, move up or down", "Scrolls the document."),
        ("🙌", "Both open hands by your face, then pull them apart", "Full screen. Bring them together to go back."),
    ],
    "inventor": [
        ("🤏", "Pinch and move", "Turns the model."),
        ("💨", "Quick sideways stroke", "Flips the model half a turn."),
        ("🙌", "Both hands apart or together", "Zoom."),
        ("🙌", "Both hands moving the same way", "Slides the model."),
        ("☝️", "One finger draws a shape", "Jarvis recognises the line, circle or rectangle."),
        ("🤏🤏", "Both hands pinching, then spread", "Draws a rectangle."),
        ("☝️☝️", "Both index fingers, then spread", "Draws a circle."),
    ],
}

TITLE = {"desktop": "Air mouse (desktop)", "hud": "Jarvis screen", "inventor": "Inventor"}

SR_GESTURE = {
    "open_palm": "Otvoren dlan", "closed_fist": "Stisnuta šaka", "grab": "Hvatanje (otvori pa stisni šaku)",
    "repulsor": "Gurni dlan prema ekranu", "spread": "Obe ruke kod lica se razdvajaju", "collapse": "Obe ruke kod lica se spajaju",
    "thumb_up": "Palac gore", "thumb_down": "Palac dole", "victory": "Znak pobede", "pointing_up": "Kažiprst gore",
    "i_love_you": "Rok znak", "swipe_left": "Otvorena šaka ulevo", "swipe_right": "Otvorena šaka udesno",
    "swipe_up": "Otvorena šaka nagore", "swipe_down": "Otvorena šaka nadole", "pinch": "Štipanje",
}

SR_ACTION = {
    "toggle_listen": "Probudi Jarvisa ili ga isključi iz slušanja", "stop": "Zaustavi Jarvisa dok govori",
    "confirm": "Potvrdi ono što je na ekranu", "cancel": "Otkaži ono što je na ekranu",
    "toggle_pointer": "Vazdušni miš uključen ili isključen", "click": "Klik",
    "fullscreen": "Panel preko celog ekrana", "expand": "Otvori ili uvećaj panel", "dismiss": "Zatvori panel",
    "send_to_tv": "Pošalji na TV", "desk_back": "Nazad (Alt+Levo)", "desk_forward": "Napred (Alt+Desno)",
    "desk_switch": "Zameni prozor (Alt+Tab)", "desk_close_tab": "Zatvori karticu: pitanje (uz air mouse)",
    "desk_close_yes": "Potvrdi zatvaranje kartice (Ctrl+W)", "desk_taskview": "Svi prozori (Win+Tab)",
    "desk_desktop": "Prikaži radnu površinu (Win+D)", "desk_play": "Pusti ili pauziraj medij",
    "desk_vol_up": "Glasnije", "desk_vol_down": "Tiše", "desk_mute": "Utišaj", "desk_shot": "Snimak ekrana",
    "desk_copy": "Kopiraj", "desk_paste": "Nalepi", "inventor_undo": "Poništi", "inventor_redo": "Ponovi",
    "inventor_fit": "Prilagodi model prozoru", "inventor_iso": "Izometrijski pogled", "inventor_front": "Pogled spreda",
    "inventor_top": "Pogled odozgo", "inventor_right": "Pogled sdesna",
    "window_big": "Ceo ekran", "window_small": "Vrati prozor",
}

SR_CONTINUOUS = {
    "desktop": [
        ("☝️", "Pomeraj kažiprst", "Kursor ga prati. Prvo to uključi znakom ✌️."),
        ("🤏", "Spoji palac i kažiprst", "Kad pustiš, to je klik. Pomeri pre nego što pustiš da bi prevukao."),
        ("🤏", "Spoji palac i srednji prst", "Desni klik."),
        ("✌️", "Dva prsta zajedno, pomeraj gore ili dole", "Skrolovanje."),
    ],
    "hud": [
        ("☝️", "Pomeraj kažiprst", "Nišan ga prati."),
        ("🤏", "Spoji prste i pomeraj", "Kružni meni se otvara oko tvoja dva spojena prsta i ostaje tu. Spojenim prstima pređi na stavku."),
        ("🤏", "Pusti prste", "Biraš označenu stavku. Ako pustiš bilo gde drugde, meni ostaje otvoren; spoji prste u njegovom centru da ga zatvoriš."),
        ("🤏", "Spoji prste na hologramu i pomeraj", "Okreće deo."),
        ("☝️", "Upri kažiprst u hologram i primakni ruku", "Ulaziš u deo (presek); što bliže, to dublje."),
        ("💨", "Brz potez rukom u stranu", "Obrće deo za pola kruga."),
        ("🤏", "Spoji prste na dokumentu i pomeraj", "Pomera ga."),
        ("🤏🤏", "Obe šake štipaju, pa se razdvoje ili spoje", "Uvećava ili smanjuje dokument ili 3D deo."),
        ("✌️", "Dva prsta zajedno, pomeraj gore ili dole", "Skroluje dokument."),
        ("🙌", "Obe otvorene ruke kod lica, pa ih razdvoji", "Ceo ekran. Spoji ih da se vratiš."),
    ],
    "inventor": [
        ("🤏", "Spoji prste i pomeraj", "Okreće model."),
        ("💨", "Brz potez rukom u stranu", "Obrće model za pola kruga."),
        ("🙌", "Obe ruke se razdvajaju ili spajaju", "Zumiranje."),
        ("🙌", "Obe ruke idu u istom smeru", "Pomera model."),
        ("☝️", "Jedan prst crta oblik", "Jarvis prepoznaje liniju, krug ili pravougaonik."),
        ("🤏🤏", "Obe šake štipaju, pa se razdvoje", "Crta pravougaonik."),
        ("☝️☝️", "Oba kažiprsta, pa se razdvoje", "Crta krug."),
    ],
}

SR_TITLE = {"desktop": "Vazdušni miš (desktop)", "hud": "Jarvis ekran", "inventor": "Inventor"}

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "gesture_help.yaml"
DEFAULT_CLOSE_AFTER_S = 45.0

_timer: threading.Timer | None = None


def close_after_s() -> float:
    try:
        import yaml

        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        value = float(raw.get("close_after_s", DEFAULT_CLOSE_AFTER_S))
    except Exception:
        return DEFAULT_CLOSE_AFTER_S
    return value if 5.0 <= value <= 600.0 else DEFAULT_CLOSE_AFTER_S


def _close_if_still(doc_id) -> None:
    from gui import web_hud
    from core.hud_state import STATE

    current = STATE.get("doc")
    if current and current.get("id") == doc_id:
        web_hud.close_doc()


def show() -> bool:
    global _timer
    from core import gesture_modes, session_rules
    from core.gestures import load_bindings
    from gui import web_hud

    r = gesture_modes.router()
    web_hud.show_doc("Gestovi" if session_rules.is_serbian() else "Gestures", tag="GESTURES",
                     html=page(r.mode, r.bindings.get(r.mode, {}), load_bindings(), r.air_mouse,
                               serbian=session_rules.is_serbian()))
    doc = web_hud._LAST.get("doc") or {}
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(close_after_s(), _close_if_still, args=(doc.get("id"),))
    _timer.daemon = True
    _timer.start()
    return True


def rows(mode: str, bindings: dict, general: dict, serbian: bool = False) -> list[tuple[str, str, str]]:
    out = []
    for gesture, (icon, name) in GESTURE.items():
        action = bindings.get(gesture) or general.get(gesture) or "none"
        if action == "none" or gesture == "pinch":
            continue
        if serbian:
            out.append((icon, SR_GESTURE.get(gesture, name), SR_ACTION.get(action, action)))
        else:
            out.append((icon, name, ACTION.get(action, action)))
    return out


def page(mode: str, bindings: dict, general: dict, air_mouse: bool, serbian: bool = False) -> str:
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

    titles, cont = (SR_TITLE, SR_CONTINUOUS) if serbian else (TITLE, CONTINUOUS)
    if serbian:
        state = "UKLJUČEN" if air_mouse else "ISKLJUČEN (pokaži ✌️ da ga uključiš)"
        head = (f'<div style="color:{TEXT}"><div style="font-size:15px">Sada: <b>{html.escape(titles.get(mode, mode))}</b>'
                f' · vazdušni miš <b>{state}</b></div>')
        labels = ("DRŽI I POMERAJ", "KRATKI POKRETI")
        foot = ('<div style="margin-top:14px;opacity:.7;font-size:12px">Reci „ruke na desktop“, „ruke na Inventor“ '
                'ili „ruke na ekran“ da promeniš režim. Glasovna komanda uvek ima prednost nad pokretom.</div></div>')
    else:
        state = "ON" if air_mouse else "OFF (show ✌️ to turn it on)"
        head = (f'<div style="color:{TEXT}"><div style="font-size:15px">Now: <b>{html.escape(titles.get(mode, mode))}</b>'
                f' · air mouse <b>{state}</b></div>')
        labels = ("HOLD OR MOVE", "SHORT GESTURES")
        foot = ('<div style="margin-top:14px;opacity:.7;font-size:12px">Say "hands on desktop", "hands on Inventor" '
                'or "hands on the screen" to switch. A voice command always wins over a gesture.</div></div>')
    body = block(labels[0], list(cont.get(mode, [])), PALETTE[1])
    body += block(labels[1], rows(mode, bindings, general, serbian), PALETTE[0])
    return head + body + foot
