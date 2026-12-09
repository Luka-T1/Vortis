"""Windows shortcut identity: the taskbar groups the running window under a pinned shortcut
only when both carry the same AppUserModelID."""
from __future__ import annotations

import sys

APP_ID = "Vortis.Assistant"


def stamp_app_id(lnk: str, app_id: str = APP_ID) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon

        store = propsys.SHGetPropertyStoreFromParsingName(lnk, None, 2, propsys.IID_IPropertyStore)  # GPS_READWRITE
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(app_id, pythoncom.VT_LPWSTR))
        store.Commit()
        return True
    except Exception as e:
        print(f"[Shortcut] app id not set: {e}")
        return False


if __name__ == "__main__":
    ok = all([stamp_app_id(p) for p in sys.argv[1:]]) if len(sys.argv) > 1 else False
    sys.exit(0 if ok else 1)
