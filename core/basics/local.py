from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request

from core.basics.wording import words
from core.strong_work import is_strong

MODELS = ("qwen3.5:4b", "qwen3.5:2b")
BASE = "http://127.0.0.1:11434"
TIMEOUT_S = 4.0
KEEP = "10m"
PASS = "DALJE"
SYSTEM = "Odgovori na srpskom, latinicom, jednom kratkom rečenicom."
FIRST = os.environ.get("VORTIS_LOCAL_FIRST", "1") != "0"     # =0 sends everything to the main model again
FIRST_NOTE = "Lokalni model kaže, a to nisam proverio, ser: "
_warmed = [0.0]
UNSURE = "Glavni model se ne javlja. Lokalni model kaže, a to nisam proverio, ser: "
ASKS = re.compile(r"^(?:(?:vortis\w*|hej|molim te|reci mi|reci|kazi mi|a|znas li|da li znas) )*"
                  r"(?:koji je|koja je|koje je|ko je|sta je|sta znaci|gde je|kako se kaze|kako se zove|objasni|prevedi|koliko je|koliko ima|zasto je|od cega)\b")
LIVE_WORDS = re.compile(r"^(?:danas\w*|sutra\w*|juce\w*|sada|sad|trenutn\w*|najnovij\w*|poslednj\w*|novi|nova|novo|cen[aeu]\w*|kosta\w*|kurs\w*|dinar\w*|"
                        r"evr\w*|dolar\w*|vreme|prognoz\w*|vest\w*|moj\w*|mog|mom|meni|mi|me|mene|nas\w*|tvoj\w*|ti|racunar\w*|laptop\w*|ekran\w*|"
                        r"fajl\w*|folder\w*|prozor\w*|program\w*|kalendar\w*|agend\w*|poruk\w*|mejl\w*|duet\w*|github\w*|rutin\w*|projek\w*|"
                        r"rezultat\w*|utakmic\w*|predsednik\w*|premijer\w*|ministar\w*|direktor\w*|prvak\w*|sati|godin\w*|ovo|ovaj|ova|to|taj|ta|"
                        r"traje|leta|let|udaljen\w*|daleko)$")


def suits(text) -> bool:
    tokens = words(text)
    if not 2 <= len(tokens) <= 12 or len(str(text)) > 120 or str(text).lstrip().startswith("["):
        return False
    return bool(ASKS.match(" ".join(tokens))) and not is_strong(text) and not any(LIVE_WORDS.match(t) for t in tokens)


def usable(answer: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", str(answer or ""), flags=re.S).strip()
    if not text or PASS in text.upper() or len(text) > 400:
        return ""
    if re.search(r"[\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff]", text):
        return ""
    return " ".join(text.replace("*", "").split())


def _post(path: str, body: dict, timeout: float):
    request = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(request, timeout=timeout)


def loaded() -> str:
    try:
        with urllib.request.urlopen(BASE + "/api/ps", timeout=0.6) as r:
            names = [m.get("name") for m in json.loads(r.read()).get("models") or []]
    except (OSError, ValueError):
        return ""
    return next((m for m in MODELS if m in names), "")


def warm(model: str = MODELS[0]) -> None:
    if time.monotonic() - _warmed[0] < 300 and _warmed[0]:
        return
    _warmed[0] = time.monotonic()

    def work():
        try:
            _post("/api/chat", {"model": model, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "zdravo"}],
                                "stream": False, "think": False, "keep_alive": KEEP, "options": {"num_predict": 1, "num_ctx": 2048}}, 60).read()
        except (OSError, ValueError) as e:
            print(f"[Basics] local model: {type(e).__name__}")

    threading.Thread(target=work, name="basics-warm", daemon=True).start()


def ask(text: str, timeout: float = TIMEOUT_S, model: str = MODELS[0]) -> str:
    end = time.monotonic() + timeout
    body = {"model": model, "stream": True, "think": False, "keep_alive": KEEP,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
            "options": {"num_predict": 90, "num_ctx": 2048, "temperature": 0}}
    out = []
    try:
        with _post("/api/chat", body, timeout) as reply:
            for line in reply:
                if time.monotonic() > end:
                    return ""
                row = json.loads(line)
                out.append((row.get("message") or {}).get("content") or "")
                if PASS in "".join(out).upper():
                    return ""
                if row.get("done"):
                    return usable("".join(out))
    except (OSError, ValueError):
        return ""
    return ""
