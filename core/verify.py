from __future__ import annotations

import base64
import io
import json
import re
import threading
import time

PROMPT = (
    "This is a screenshot of the user's screen. Question: is the following clearly visible and "
    "readable on it, not hidden behind another window, not cut off and not a broken or empty "
    "picture?\n{what}\nAnswer with JSON only: {{\"visible\": true or false, \"problem\": \"short reason "
    "when not visible\"}}"
)
MAX_W = 640
_busy = threading.Lock()


def _screenshot() -> bytes:
    import mss
    import mss.tools
    from PIL import Image

    from core import privacy

    with mss.mss() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        shot = sct.grab(mon)
        png = mss.tools.to_png(shot.rgb, shot.size)
    png, _ = privacy.redact_screen(png, (mon["left"], mon["top"]))
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if img.width > MAX_W:
        img = img.resize((MAX_W, round(img.height * MAX_W / img.width)))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return buf.getvalue()


class NoLocalModel(RuntimeError):
    pass


def _local(image: bytes, prompt: str, timeout: float) -> str:
    import httpx

    from core import models

    conf = models.ollama_config(models.settings())
    model = str(conf.get("vision_model") or conf.get("model") or "")
    base = str(conf.get("base_url") or "").rstrip("/")
    if not model or not base or not models.last_installed(base):
        raise NoLocalModel
    base = base[:-3] if base.endswith("/v1") else base
    body = {"model": model, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt,
                          "images": [base64.b64encode(image).decode()]}]}
    with httpx.Client(timeout=timeout, trust_env=False) as cl:
        r = cl.post(base + "/api/chat", json=body)
        r.raise_for_status()
        return str((r.json().get("message") or {}).get("content") or "")


def _cloud(image: bytes, prompt: str, timeout: float) -> str:
    from google.genai import types

    from core import gemini

    return str(gemini.text([types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt],
                           tier=gemini.FAST, timeout_ms=int(timeout * 1000)) or "")


def _parse(text: str) -> tuple[bool | None, str]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None, ""
    try:
        data = json.loads(m.group(0))
    except Exception:
        return None, ""
    vis = data.get("visible")
    return (vis if isinstance(vis, bool) else None), str(data.get("problem") or "")[:200]


def visible(what: str, timeout: float = 40.0) -> tuple[bool | None, str]:
    try:
        image = _screenshot()
    except Exception as e:
        return None, f"screen could not be captured: {e}"
    prompt = PROMPT.format(what=str(what)[:300])
    for ask in (_local, _cloud):
        try:
            ok, problem = _parse(ask(image, prompt, timeout))
            if ok is not None:
                return ok, problem
        except NoLocalModel:
            continue
        except Exception as e:
            print(f"[Verify] {ask.__name__.strip('_')} check failed: {str(e)[:120]}")
    return None, "no model could check the screen"


def after_show(what: str, player=None, retry=None, delay: float = 1.5) -> None:
    def work():
        if not _busy.acquire(blocking=False):
            return
        try:
            check()
        finally:
            _busy.release()

    from core import hud_views

    shown_at = time.monotonic()

    def check():
        time.sleep(delay)
        if hud_views.closed_since(shown_at):
            return
        ok, problem = visible(what)
        if ok is not False or hud_views.closed_since(shown_at):
            return                              # seen, or the user has closed it since
        print(f"[Verify] not visible: {what[:60]} ({problem})")
        if retry:
            try:
                retry()
            except Exception:
                pass
            time.sleep(delay)
            ok, problem = visible(what)
            if ok is not False or hud_views.closed_since(shown_at):
                return
        say = getattr(player, "request_say", None) if player else None
        if callable(say):
            say(f"What you just showed ({what[:120]}) is NOT visible on the user's screen: {problem}. "
                "Tell the user in one short sentence and fix it; do not claim it is on screen.")

    threading.Thread(target=work, daemon=True, name="verify-shown").start()
