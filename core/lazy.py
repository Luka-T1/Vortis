from __future__ import annotations

import importlib
import importlib.util
import threading


class LazyModule:
    def __init__(self, name: str):
        self.__dict__["_lazy_name"] = name

    def __getattr__(self, attr: str):
        return getattr(importlib.import_module(self._lazy_name), attr)


def available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def warm(*names: str) -> threading.Thread:
    def load() -> None:
        for name in names:
            try:
                importlib.import_module(name)
            except Exception as e:
                print(f"[Start] {name}: {e}", flush=True)

    t = threading.Thread(target=load, name="module-warmup", daemon=True)
    t.start()
    return t
