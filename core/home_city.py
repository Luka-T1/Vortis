from __future__ import annotations


def _remembered_city() -> str:
    try:
        from memory.memory_manager import load_memory
        city = (load_memory().get("identity") or {}).get("city") or {}
        value = city.get("value") if isinstance(city, dict) else city
        return str(value or "").strip()
    except Exception:
        return ""
