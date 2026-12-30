"""
core/cameras.py - which cameras this computer has, by name, and the one the
user chose.

    list_cameras()     [{"index", "name"}] in the order OpenCV numbers them
    chosen()           the chosen camera's index now, or None (automatic)
    find(spoken)       the listed camera a spoken name means, or None
    save_choice(i, n)  remember a choice (None: automatic)
    backend()          the OpenCV backend that numbering belongs to
    in_use_by()        the program holding a camera now ("" when none is known)
    open_fast(i, want) the same device through Media Foundation, or None

WHY BY NAME
    OpenCV knows cameras by number only, and the numbers are not stable: a
    virtual camera installed, a webcam plugged into another port, and "camera
    1" is something else. So the choice is kept as the device's NAME
    (camera_name in the config) and turned into a number each time from the
    same list the number belongs to. The number is also saved as camera_index,
    which core/webcam.py falls back to when names cannot be read.

WHERE THE NAMES COME FROM
    Windows   DirectShow's own list of video input devices (ICreateDevEnum,
              through comtypes): exactly the list OpenCV's DirectShow backend
              numbers, which is the backend core/webcam.py opens with.
    Linux     /sys/class/video4linux/videoN/name - N is OpenCV's number. A
              device's extra nodes (metadata) cannot film and are left out.
    Else      "Camera 1", "Camera 2"... - numbers that open, without names.

FRAMES A SECOND (open_fast)
    Through DirectShow many webcams ignore the request for MJPG and send raw
    pictures, which USB carries only ~12 times a second at 720p; Media
    Foundation gave 30 on the same camera (measured by MARK 58, not here). The
    device is found by its NAME in Media Foundation's own list. It needs
    OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0 before OpenCV loads: with them
    on, opening takes about 10 s. `"camera_fast": false` in the settings keeps
    DirectShow only.

Nothing here keeps a frame: listing opens no camera on Windows or Linux.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
WARM_UP = 3.0                # s Media Foundation may take to send its first frame

_lock = threading.Lock()
_cache: tuple[float, list[dict]] = (0.0, [])
CACHE_S = 30.0


# ── Windows: DirectShow's list ───────────────────────────────────────────────

def _directshow_names() -> list[str] | None:
    """Video input devices in DirectShow's order, or None when it cannot be read."""
    try:
        import comtypes
        import comtypes.client
        from comtypes import GUID, COMMETHOD, HRESULT, IUnknown
        from ctypes import POINTER, c_ulong, c_void_p, byref
        from comtypes.automation import VARIANT
        from comtypes.persist import IPropertyBag
    except Exception:
        return None

    class IMoniker(IUnknown):
        # IPersist, IPersistStream, then IMoniker; only BindToStorage is called,
        # the others are here to keep the table in its order.
        _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetClassID", (["out"], POINTER(GUID), "pClassID")),
            COMMETHOD([], HRESULT, "IsDirty"),
            COMMETHOD([], HRESULT, "Load", (["in"], c_void_p, "pStm")),
            COMMETHOD([], HRESULT, "Save", (["in"], c_void_p, "pStm"), (["in"], c_ulong, "fClearDirty")),
            COMMETHOD([], HRESULT, "GetSizeMax", (["out"], c_void_p, "pcbSize")),
            COMMETHOD([], HRESULT, "BindToObject", (["in"], c_void_p, "pbc"), (["in"], c_void_p, "pmkToLeft"),
                      (["in"], POINTER(GUID), "riidResult"), (["out"], POINTER(c_void_p), "ppvResult")),
            COMMETHOD([], HRESULT, "BindToStorage", (["in"], c_void_p, "pbc"), (["in"], c_void_p, "pmkToLeft"),
                      (["in"], POINTER(GUID), "riid"), (["out"], POINTER(POINTER(IPropertyBag)), "ppvObj")),
        ]

    class IEnumMoniker(IUnknown):
        _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Next", (["in"], c_ulong, "celt"),
                      (["out"], POINTER(POINTER(IMoniker)), "rgelt"),
                      (["out"], POINTER(c_ulong), "pceltFetched")),
        ]

    class ICreateDevEnum(IUnknown):
        _iid_ = GUID("{29840822-5B84-11D0-BD3B-00A0C911CE86}")
        _methods_ = [
            COMMETHOD([], HRESULT, "CreateClassEnumerator", (["in"], POINTER(GUID), "clsidDeviceClass"),
                      (["out"], POINTER(POINTER(IEnumMoniker)), "ppEnumMoniker"),
                      (["in"], c_ulong, "dwFlags")),
        ]

    names: list[str] = []
    try:
        comtypes.CoInitialize()
    except OSError:
        pass                                   # already initialised on this thread
    try:
        dev_enum = comtypes.client.CreateObject(
            GUID("{62BE5D10-60EB-11d0-BD3B-00A0C911CE86}"), interface=ICreateDevEnum)
        video = GUID("{860BB310-5D01-11d0-BD3B-00A0C911CE86}")
        enum = dev_enum.CreateClassEnumerator(byref(video), 0)
        if not enum:                           # S_FALSE: no device in the category
            return []
        while True:
            try:
                moniker, fetched = enum.Next(1)
            except Exception:
                break
            if not fetched or not moniker:
                break
            name = ""
            try:
                bag = moniker.BindToStorage(None, None, byref(IPropertyBag._iid_))
                # pVar is [in, out]: comtypes hands back what it holds.
                name = str(bag.Read("FriendlyName", VARIANT(), None) or "")
            except Exception:
                pass
            names.append(name.strip())
        return names
    except Exception as e:
        print(f"[Cameras] DirectShow's list could not be read: {type(e).__name__}: {e}")
        return None


def _media_foundation_names() -> list[str] | None:
    """Video capture devices in Media Foundation's order (OpenCV's MSMF
    numbering), or None when it cannot be read. Plain ctypes: MFStartup,
    MFCreateAttributes + SetGUID(source type = video capture),
    MFEnumDeviceSources, IMFActivate::GetAllocatedString(friendly name)."""
    if sys.platform != "win32":
        return None
    import ctypes
    import uuid
    from ctypes import POINTER, WINFUNCTYPE, HRESULT, byref, c_uint32, c_void_p, c_wchar_p

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8)]

    def guid(text):
        u, g = uuid.UUID(text), _GUID()
        g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
        g.Data4[:] = list(u.bytes[8:])
        return g

    def method(obj, index, *argtypes):
        table = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
        return WINFUNCTYPE(HRESULT, c_void_p, *argtypes)(table[index])

    # IMFAttributes: Release 2, GetAllocatedString 13, SetGUID 24
    SOURCE_TYPE = "c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3"
    VIDEO_CAPTURE = "8ac3587a-4ae7-42d8-99e0-0a6013eef90f"
    FRIENDLY_NAME = "60d0e559-52f8-4fa2-bbce-acdb34a8ec01"
    try:
        mfplat, mf, ole = ctypes.WinDLL("mfplat"), ctypes.WinDLL("mf"), ctypes.WinDLL("ole32")
        if mfplat.MFStartup(0x00020070, 0) < 0:
            return None
        attrs = c_void_p()
        if mfplat.MFCreateAttributes(byref(attrs), 1) < 0 or not attrs:
            return None
        names: list[str] = []
        try:
            method(attrs, 24, POINTER(_GUID), POINTER(_GUID))(attrs, byref(guid(SOURCE_TYPE)),
                                                             byref(guid(VIDEO_CAPTURE)))
            devices, count = POINTER(c_void_p)(), c_uint32()
            if mf.MFEnumDeviceSources(attrs, byref(devices), byref(count)) < 0:
                return None
            for i in range(count.value):
                dev = devices[i]
                text, n = c_wchar_p(), c_uint32()
                try:
                    method(dev, 13, POINTER(_GUID), POINTER(c_wchar_p), POINTER(c_uint32))(
                        dev, byref(guid(FRIENDLY_NAME)), byref(text), byref(n))
                    names.append(str(text.value or "").strip())
                    ole.CoTaskMemFree(text)
                except OSError:
                    names.append("")
                method(dev, 2)(dev)
            ole.CoTaskMemFree(devices)
        finally:
            method(attrs, 2)(attrs)
        return names
    except OSError as e:
        print(f"[Cameras] Media Foundation's list could not be read: {e}")
        return None


# ── Linux: video4linux ───────────────────────────────────────────────────────

def _v4l_cameras(root: Path = Path("/sys/class/video4linux")) -> list[dict] | None:
    if not root.is_dir():
        return None
    out = []
    for node in root.glob("video*"):
        try:
            n = int(node.name[5:])
        except ValueError:
            continue
        try:
            if (node / "index").read_text().strip() not in ("", "0"):
                continue                       # a second node of one device: metadata
        except OSError:
            pass
        try:
            name = (node / "name").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            name = ""
        out.append({"index": n, "name": name or f"Camera {n + 1}"})
    return sorted(out, key=lambda c: c["index"])


# ── everywhere ───────────────────────────────────────────────────────────────

def backend() -> int:
    """The OpenCV backend the list belongs to."""
    import cv2
    if sys.platform == "win32":
        return cv2.CAP_DSHOW
    if sys.platform.startswith("linux"):
        return getattr(cv2, "CAP_V4L2", cv2.CAP_ANY)
    return cv2.CAP_ANY


def open_index(index: int):
    """The camera at `index` of list_cameras(), opened the same way, or None."""
    import cv2
    cap = cv2.VideoCapture(int(index), backend())
    if not cap.isOpened():
        cap.release()
        return None
    return cap


def open_fast(index: int, want: tuple[int, int, int] | None = None):
    """The camera at `index` of list_cameras() opened the way that gives the
    most frames a second, or None (then open_index is the way). Windows: the
    device of the same name (the same n-th of that name) in Media
    Foundation's list. Elsewhere: None - one way to open it.

    `want`: (width, height, frames a second) - asked AT the opening: once its
    stream runs, Media Foundation answers a new size by sending frames OpenCV
    cannot take (measured: 0 good frames of 76)."""
    if sys.platform != "win32":
        return None
    import cv2
    try:
        cams = list_cameras()
        name = next(c["name"] for c in cams if c["index"] == int(index))
    except (StopIteration, Exception):
        return None
    mf = _media_foundation_names()
    if not mf:
        return None
    base, nth = name, 1                       # list_cameras() writes a second "X" as "X (2)"
    if name.endswith(")") and " (" in name:
        head, _, tail = name.rpartition(" (")
        if tail[:-1].isdigit():
            base, nth = head, int(tail[:-1])
    hits = [i for i, n in enumerate(mf) if n == base]
    if len(hits) < nth:
        return None
    params = []
    if want:
        params = [cv2.CAP_PROP_FRAME_WIDTH, int(want[0]), cv2.CAP_PROP_FRAME_HEIGHT, int(want[1]),
                  cv2.CAP_PROP_FPS, int(want[2])]
    cap = cv2.VideoCapture(hits[nth - 1], cv2.CAP_MSMF, params)
    if not cap.isOpened():
        cap.release()
        return None
    # Media Foundation starts the stream after opening: its first reads fail
    # for a moment (~0.5 s measured) - a camera warming up, not one that fails.
    deadline = time.monotonic() + WARM_UP
    while time.monotonic() < deadline:
        try:
            ok, _frame = cap.read()
        except Exception:
            ok = False
        if ok:
            return cap
        time.sleep(0.05)
    cap.release()
    return None


def _numbered(count: int = 6) -> list[dict]:
    out = []
    for i in range(count):
        cap = open_index(i)
        if cap is not None:
            cap.release()
            out.append({"index": i, "name": f"Camera {i + 1}"})
    return out


def list_cameras(refresh: bool = False) -> list[dict]:
    """[{"index", "name"}] - every camera, in OpenCV's numbering. Names are the
    system's own; two devices of one name get "(2)" after the second. Cached
    for a short while: the HUD and the voice tool ask often."""
    global _cache
    with _lock:
        stamp, cams = _cache
        if cams and not refresh and time.monotonic() - stamp < CACHE_S:
            return [dict(c) for c in cams]
        if sys.platform == "win32":
            names = _directshow_names()
            cams = ([{"index": i, "name": n or f"Camera {i + 1}"} for i, n in enumerate(names)]
                    if names is not None else _numbered())
        else:
            cams = _v4l_cameras()
            if cams is None:
                cams = _numbered()
        seen: dict[str, int] = {}
        for c in cams:
            seen[c["name"]] = seen.get(c["name"], 0) + 1
            if seen[c["name"]] > 1:
                c["name"] = f"{c['name']} ({seen[c['name']]})"
        _cache = (time.monotonic(), cams)
        return [dict(c) for c in cams]


def chosen(cams: list[dict] | None = None) -> int | None:
    """The chosen camera's index now: found by its name, or the saved number
    when no name was chosen. None: automatic, or the chosen camera is not
    connected."""
    try:
        from memory.config_manager import load_api_keys
        cfg = load_api_keys()
    except Exception:
        return None
    name = str(cfg.get("camera_name") or "").strip()
    if name:
        for c in (cams if cams is not None else list_cameras()):
            if c["name"] == name:
                return int(c["index"])
        return None
    idx = cfg.get("camera_index")
    try:
        return None if idx is None else int(idx)
    except (TypeError, ValueError):
        return None


def find(spoken: str, cams: list[dict] | None = None) -> dict | None:
    """The listed camera a spoken name means: its number ("camera 2"), the
    same name, or every word of the spoken name inside the listed one
    ("droidcam" -> "DroidCam Source 3"). None when nothing clearly matches."""
    import re

    from core.appidentity import fold
    cams = cams if cams is not None else list_cameras()
    text = (spoken or "").strip()
    if not text or not cams:
        return None
    m = re.fullmatch(r"(?:camera|cam|webcam)?\s*#?\s*(\d+)", text, re.I)
    if m:
        n = int(m.group(1))
        return next((c for c in cams if c["index"] == n - 1), None)
    q = fold(text)
    for c in cams:
        if fold(c["name"]) == q:
            return c
    words = [w for w in re.split(r"\s+", text.lower()) if w and w not in ("camera", "the", "my")]
    hits = [c for c in cams if words and all(fold(w) in fold(c["name"]) for w in words)]
    return hits[0] if len(hits) == 1 else None


def save_choice(index: int | None, name: str = "") -> None:
    """Remember the user's camera (None: automatic - the first camera, 0)."""
    from memory.config_manager import update_config
    if index is not None:
        update_config(camera_name=str(name or ""), camera_index=int(index))
    else:
        update_config(camera_name="", camera_index=0)


# ── who holds it ─────────────────────────────────────────────────────────────

def _friendly(app_id: str) -> str:
    """"Microsoft.WindowsCamera_8wekyb3d8bbwe" -> "WindowsCamera";
    "C:#Program Files#obs-studio#bin#64bit#obs64.exe" -> "obs64"."""
    app_id = str(app_id or "")
    if "#" in app_id or app_id.lower().endswith(".exe"):
        name = app_id.replace("#", "\\").split("\\")[-1]
        return name[:-4] if name.lower().endswith(".exe") else name
    return app_id.split("_")[0].split(".")[-1]


def _windows_holders() -> list[str]:
    """Windows keeps, per program, when it last started and stopped using the
    camera (Settings > Privacy > Camera reads the same): a stop of 0 means
    using it now."""
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
    own = {Path(sys.executable).name.lower()}
    out: list[str] = []

    def walk(path: str) -> None:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with key:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(key, i)
                except OSError:
                    break
                i += 1
                if sub == "NonPackaged":
                    walk(path + "\\" + sub)
                    continue
                try:
                    with winreg.OpenKey(key, sub) as k:
                        start = winreg.QueryValueEx(k, "LastUsedTimeStart")[0]
                        stop = winreg.QueryValueEx(k, "LastUsedTimeStop")[0]
                except OSError:
                    continue
                if start and not stop:
                    exe = sub.replace("#", "\\").split("\\")[-1].lower()
                    if exe not in own:
                        out.append(_friendly(sub))
    walk(base)
    return out


def _linux_holders() -> list[str]:
    """Programs with a /dev/video device open (their own /proc entries)."""
    import os
    out: list[str] = []
    me = os.getpid()
    for pid_dir in Path("/proc").iterdir():
        if not pid_dir.name.isdigit() or int(pid_dir.name) == me:
            continue
        try:
            for fd in (pid_dir / "fd").iterdir():
                if os.readlink(fd).startswith("/dev/video"):
                    out.append((pid_dir / "comm").read_text().strip())
                    break
        except OSError:
            continue
    return out



def in_use_by() -> str:
    """The program holding a camera right now, as a person reads its name -
    "" when none is known (or this system does not say)."""
    try:
        if sys.platform == "win32":
            found = _windows_holders()
        elif sys.platform.startswith("linux"):
            found = _linux_holders()
        else:
            found = []
    except Exception:
        found = []
    return found[0] if found else ""


# ── Automatic choice: the first camera that really films ─────────────────────
# Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0 (core/cameras.films and
# actions/screen_processor._detect_camera_index). With no camera chosen, index 0 used to be
# opened blindly; a virtual camera whose app is closed (NVIDIA Broadcast, DroidCam), an IR
# emitter or a closed shutter sits there too and sends one flat or frozen picture.
STILL_DIFF = 0.05
_auto: list = [None]


def films(cap, reads: int = 16, pause: float = 0.03) -> bool:
    """Detail in the picture AND frames that keep changing (a real sensor always has noise)."""
    import numpy as np

    prev, moving = None, 0
    for _ in range(reads):
        ok, frame = cap.read()
        if ok and frame is not None:
            cur = np.asarray(frame, dtype=np.float32)
            if (prev is not None and float(cur.std()) > 12.0 and prev.shape == cur.shape
                    and float(np.abs(cur - prev).mean()) > STILL_DIFF):
                moving += 1
                if moving >= 4:
                    return True
            prev = cur
        if pause:
            time.sleep(pause)
    return False


def auto_index(cams: list[dict] | None = None, opener=None, refresh: bool = False) -> int:
    """The first listed camera that films; 0 when none does. Found once per run."""
    if _auto[0] is not None and not refresh:
        return _auto[0]
    found = 0
    for c in (cams if cams is not None else list_cameras()):
        cap = None
        try:
            cap = (opener or open_index)(int(c["index"]))
            if cap is not None and cap.isOpened() and films(cap):
                found = int(c["index"])
                break
        except Exception:
            pass
        finally:
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass
    print(f"[Camera] automatic choice: camera {found}", flush=True)
    _auto[0] = found
    return found
