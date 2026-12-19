"""Parameters that remember what was read, so a misspelt one is refused instead of ignored."""
from __future__ import annotations

from typing import Any, Callable

from core.inventor.ops import ModelError


class Params(dict):
    def __init__(self, p: dict):
        super().__init__(p)
        self.read: set = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def strict(p: dict, kind_key: str, build: Callable[[Params], Any]) -> Any:
    """Run build with p; anything given but never used fails the step, so it is rolled back."""
    q = Params(p)
    out = build(q)
    unused = sorted(set(q) - q.read - {kind_key})
    if unused:
        raise ModelError(f"{p.get(kind_key)} does not use: {', '.join(unused)}; check the spelling, nothing was changed")
    return out
