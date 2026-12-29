"""Where the user lives, as Windows knows it.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0 (core/region.py).
"""
from __future__ import annotations

import locale
import os
import re
import sys

NAMES = {"RS": "Serbia", "BA": "Bosnia and Herzegovina", "ME": "Montenegro", "HR": "Croatia",
         "MK": "North Macedonia", "SI": "Slovenia", "DE": "Germany", "AT": "Austria",
         "CH": "Switzerland", "GB": "the United Kingdom", "US": "the United States",
         "FR": "France", "IT": "Italy", "ES": "Spain", "TR": "Turkey", "RU": "Russia"}


def home_country() -> str:
    """ISO code of where the user lives (Windows home location, not the display language)."""
    override = os.environ.get("VORTIS_COUNTRY", "").strip().upper()
    if re.fullmatch(r"[A-Z]{2}", override):
        return override
    if sys.platform.startswith("win"):
        try:
            import ctypes
            k = ctypes.windll.kernel32
            buf = ctypes.create_unicode_buffer(16)
            try:
                if k.GetUserDefaultGeoName(buf, 16) and re.fullmatch(r"[A-Z]{2}", buf.value):
                    return buf.value
            except AttributeError:
                pass
            geo = k.GetUserGeoID(16)
            if k.GetGeoInfoW(geo, 4, buf, 16, 0) and re.fullmatch(r"[A-Z]{2}", buf.value):
                return buf.value
        except Exception:
            pass
    for var in ("LC_ALL", "LC_ADDRESS", "LANG"):
        m = re.match(r"[a-z]{2,3}_([A-Z]{2})", os.environ.get(var, ""))
        if m:
            return m.group(1)
    try:
        m = re.match(r"[a-z]{2,3}_([A-Z]{2})", locale.getlocale()[0] or "")
        if m:
            return m.group(1)
    except Exception:
        pass
    return ""


def country_name(code: str) -> str:
    return NAMES.get(str(code or "").upper(), str(code or "").upper())
