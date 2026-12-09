from __future__ import annotations

import sys

_GW_HWNDPREV = 3
_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_LAYERED = 0x00080000
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_CLOAKED = 14
_MONITOR_DEFAULTTONEAREST = 2
_RGN_DIFF = 4
_NULLREGION = 1

_api = None


def _load():
    global _api
    if _api is None:
        import ctypes
        from ctypes import wintypes as W

        user = ctypes.WinDLL("user32")
        gdi = ctypes.WinDLL("gdi32")
        dwm = ctypes.WinDLL("dwmapi")

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]

        user.GetWindow.restype = W.HWND
        user.GetWindow.argtypes = [W.HWND, W.UINT]
        user.MonitorFromWindow.restype = W.HANDLE
        user.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
        user.GetMonitorInfoW.argtypes = [W.HANDLE, ctypes.POINTER(MONITORINFO)]
        user.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user.GetWindowLongPtrW.argtypes = [W.HWND, ctypes.c_int]
        user.IsWindowVisible.argtypes = [W.HWND]
        user.IsIconic.argtypes = [W.HWND]
        user.GetClientRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        user.ClientToScreen.argtypes = [W.HWND, ctypes.POINTER(W.POINT)]
        user.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        gdi.CreateRectRgn.restype = W.HANDLE
        gdi.CombineRgn.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE, ctypes.c_int]
        gdi.DeleteObject.argtypes = [W.HANDLE]
        dwm.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, ctypes.c_void_p, W.DWORD]
        _api = (ctypes, W, user, gdi, dwm, MONITORINFO)
    return _api


def _cloaked(hwnd) -> bool:
    ctypes, W, _user, _gdi, dwm, _mi = _load()
    v = W.DWORD(0)
    if dwm.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v)) != 0:
        return False
    return bool(v.value)


def _frame(hwnd):
    ctypes, W, user, _gdi, dwm, _mi = _load()
    r = W.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user.GetWindowRect(hwnd, ctypes.byref(r))
    return r


def _visible_area(hwnd):
    ctypes, W, user, _gdi, _dwm, MONITORINFO = _load()
    r = W.RECT()
    if not user.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    p = W.POINT(0, 0)
    user.ClientToScreen(hwnd, ctypes.byref(p))
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    if not user.GetMonitorInfoW(user.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST), ctypes.byref(mi)):
        return None
    m = mi.rcMonitor
    left, top = max(p.x, m.left), max(p.y, m.top)
    right, bottom = min(p.x + r.right, m.right), min(p.y + r.bottom, m.bottom)
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _occluder(hwnd) -> bool:
    _ctypes, _W, user, _gdi, _dwm, _mi = _load()
    if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
        return False
    ex = user.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
    if ex & (_WS_EX_TRANSPARENT | _WS_EX_LAYERED):
        return False
    return not _cloaked(hwnd)


def covered(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    _ctypes, _W, user, gdi, _dwm, _mi = _load()
    if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
        return False
    if _cloaked(hwnd):
        return True
    area = _visible_area(hwnd)
    if area is None:
        return True
    rest = gdi.CreateRectRgn(*area)
    try:
        h = user.GetWindow(hwnd, _GW_HWNDPREV)
        while h:
            if _occluder(h):
                f = _frame(h)
                if f.right > f.left and f.bottom > f.top:
                    cut = gdi.CreateRectRgn(f.left, f.top, f.right, f.bottom)
                    kind = gdi.CombineRgn(rest, rest, cut, _RGN_DIFF)
                    gdi.DeleteObject(cut)
                    if kind == _NULLREGION:
                        return True
            h = user.GetWindow(h, _GW_HWNDPREV)
        return False
    finally:
        gdi.DeleteObject(rest)
