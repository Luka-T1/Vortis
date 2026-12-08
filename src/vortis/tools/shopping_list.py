"""A persistent shopping list the assistant can read and change by voice."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from vortis.core.registry import ToolRegistry
from vortis.core.types import ToolResult
from vortis.tools._stubs import BaseTool, ToolSpec

_LOCK = threading.Lock()
_ACTIONS = ("add", "remove", "bought", "list", "clear", "spend")
MAX_ITEMS = 200


def _default_path() -> Path:
    from vortis.core.config import get_data_dir

    return get_data_dir() / "shopping_list.json"


def item_key(name: str) -> str:
    """Normalise an item name so "Milk ", "milk" and "MILK" match."""
    return re.sub(r"\s+", " ", name).strip().casefold()


def _fmt_qty(qty: float) -> str:
    return str(int(qty)) if float(qty).is_integer() else f"{qty:g}"


class ShoppingList:
    """JSON-backed list of items with quantities and optional prices."""

    def __init__(self, path: Optional[Path] = None, clock=time.time) -> None:
        self.path = Path(path) if path else _default_path()
        self._clock = clock

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"items": {}, "spent": []}
        if not isinstance(data, dict):
            return {"items": {}, "spent": []}
        items = data.get("items") if isinstance(data.get("items"), dict) else {}
        spent = data.get("spent") if isinstance(data.get("spent"), list) else []
        return {"items": items, "spent": spent}

    def _save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.path)

    def items(self) -> List[Dict[str, Any]]:
        with _LOCK:
            data = self._load()
        return sorted(data["items"].values(), key=lambda i: i.get("added", 0))

    def add(self, name: str, qty: float = 1, unit: str = "") -> Dict[str, Any]:
        key = item_key(name)
        if not key:
            raise ValueError("Say which item to add.")
        if qty <= 0:
            raise ValueError("Quantity must be positive.")
        with _LOCK:
            data = self._load()
            items = data["items"]
            if key in items:
                item = items[key]
                if unit and item.get("unit") and item["unit"] != unit:
                    raise ValueError(
                        f"{item['name']} is listed in {item['unit']}, not {unit}."
                    )
                item["qty"] = float(item.get("qty", 0)) + qty
                item["unit"] = item.get("unit") or unit
            else:
                if len(items) >= MAX_ITEMS:
                    raise ValueError("The shopping list is full.")
                items[key] = {
                    "name": re.sub(r"\s+", " ", name).strip(),
                    "qty": float(qty),
                    "unit": unit,
                    "added": self._clock(),
                }
            self._save(data)
            return dict(items[key])

    def remove(self, name: str) -> bool:
        key = item_key(name)
        with _LOCK:
            data = self._load()
            if data["items"].pop(key, None) is None:
                return False
            self._save(data)
            return True

    def bought(self, name: str, price: Optional[float] = None) -> Dict[str, Any]:
        """Take an item off the list and record what it cost."""
        key = item_key(name)
        if price is not None and price < 0:
            raise ValueError("Price cannot be negative.")
        with _LOCK:
            data = self._load()
            item = data["items"].pop(key, None)
            if item is None:
                raise KeyError(name)
            entry = {"name": item["name"], "price": price, "at": self._clock()}
            data["spent"].append(entry)
            self._save(data)
            return entry

    def clear(self) -> int:
        with _LOCK:
            data = self._load()
            count = len(data["items"])
            data["items"] = {}
            self._save(data)
            return count

    def spend(self, since: float = 0.0) -> float:
        with _LOCK:
            spent = self._load()["spent"]
        return sum(
            float(e["price"])
            for e in spent
            if isinstance(e, dict)
            and isinstance(e.get("price"), (int, float))
            and float(e.get("at", 0)) >= since
        )


def describe(item: Dict[str, Any]) -> str:
    qty = float(item.get("qty", 1))
    unit = item.get("unit") or ""
    if qty == 1 and not unit:
        return item["name"]
    return f"{item['name']} ({_fmt_qty(qty)}{' ' + unit if unit else ''})"


@ToolRegistry.register("shopping_list")
class ShoppingListTool(BaseTool):
    """Add, tick off and read the shopping list."""

    tool_id = "shopping_list"

    def __init__(self, store: Optional[ShoppingList] = None) -> None:
        self._store = store

    @property
    def store(self) -> ShoppingList:
        if self._store is None:
            self._store = ShoppingList()
        return self._store

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="shopping_list",
            description=(
                "The user's shopping list. 'add' puts an item on it (adding"
                " to the quantity if it is already there); 'remove' takes it"
                " off; 'bought' ticks it off and can record the price; 'list'"
                " reads it; 'clear' empties it; 'spend' totals recorded prices"
                " over the last 'days' days."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(_ACTIONS)},
                    "item": {"type": "string"},
                    "quantity": {"type": "number"},
                    "unit": {"type": "string", "description": "e.g. kg, l"},
                    "price": {"type": "number"},
                    "days": {"type": "integer", "description": "For spend"},
                },
                "required": ["action"],
            },
            category="assistant",
        )

    def _result(self, text: str, success: bool = True) -> ToolResult:
        return ToolResult(tool_name="shopping_list", content=text, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "").strip().lower()
        name = str(params.get("item") or "").strip()
        store = self.store
        try:
            if action == "add":
                qty = float(params.get("quantity") or 1)
                item = store.add(name, qty, str(params.get("unit") or "").strip())
                return self._result(f"On the list: {describe(item)}.")
            if action == "remove":
                if store.remove(name):
                    return self._result(f"Removed {name}.")
                return self._result(f"{name} is not on the list.", success=False)
            if action == "bought":
                price = params.get("price")
                store.bought(name, float(price) if price is not None else None)
                return self._result(f"Ticked off {name}.")
            if action == "list":
                items = store.items()
                if not items:
                    return self._result("The shopping list is empty.")
                return self._result("\n".join(f"- {describe(i)}" for i in items))
            if action == "clear":
                return self._result(f"Cleared {store.clear()} item(s).")
            if action == "spend":
                days = int(params.get("days") or 30)
                total = store.spend(since=time.time() - days * 86400)
                return self._result(f"Spent {total:.2f} in the last {days} days.")
        except KeyError:
            return self._result(f"{name} is not on the list.", success=False)
        except (TypeError, ValueError) as exc:
            return self._result(str(exc), success=False)
        return self._result(
            f"Unknown action. Use one of: {', '.join(_ACTIONS)}.", success=False
        )


__all__ = ["ShoppingList", "ShoppingListTool", "item_key"]
