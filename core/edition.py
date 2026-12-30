"""
core/edition.py — which program this is, for plugins that ask.

Plugins written for Torvis (the same plugin file runs in both) check
`edition.is_product()` to switch off what only the paid product has (the relay,
the licence, the phone service). Vortis is never the
product and has no relay.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations


def load() -> dict:
    return {}


def is_product() -> bool:
    return False


def name() -> str:
    try:
        from memory.config_manager import get_assistant_name
        return get_assistant_name() or "Vortis"
    except Exception:
        return "Vortis"


def mark() -> str:
    return "Vortis"


def relay() -> dict:
    """No relay: everything goes to the user's own providers."""
    return {}


def link(kind: str) -> str:
    return ""


def terms_version() -> str:
    return ""
