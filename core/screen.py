from __future__ import annotations

import time
from typing import Callable

from core.hud_state import STATE

LAST: dict = {}
_SEQ = [0]
_providers: dict[str, Callable] = {}
before_show: list[Callable[[], None]] = []


def show_doc(title: str, *, tag: str = "", text: str = "", html: str = "", image: str = "",
             file: str = "", keep: bool = False) -> None:
    if not _providers:
        raise RuntimeError("the Vortis window is not open")
    _SEQ[0] += 1
    doc = {"id": _SEQ[0], "title": title or "", "tag": tag or time.strftime("%H:%M"),
           "text": text or "", "html": html or "", "keep": keep}
    if image:
        doc["image"], doc["file"] = image, file
    LAST["doc"] = doc
    for prepare in before_show:
        prepare()
    STATE.update(doc=doc)


def close_doc() -> bool:
    if STATE.get("doc"):
        STATE.update(doc=None)
        return True
    return False


def provide(name: str, fn: Callable) -> None:
    _providers[name] = fn


def call(name: str, *args):
    fn = _providers.get(name)
    if fn is None:
        raise RuntimeError(f"the Vortis window does not offer '{name}' right now")
    return fn(*args)
