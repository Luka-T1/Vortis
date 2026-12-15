from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import psutil

from core import procsnap

ROOT = Path(__file__).resolve().parents[2]
GB = 1024 ** 3
SAMPLE_S = 0.6
TOP_SAMPLE_S = 1.0
HOSTS = (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443))
NET_TIMEOUT = 1.5
IDLE = {"system idle process", "idle", "?"}
NICE = {"svchost": "Windows servisi (svchost)", "msmpeng": "Windows Defender (msmpeng)", "memory compression": "Memory Compression",
        "pythonw": "Vortis (pythonw)", "python": "python", "msedge": "Microsoft Edge", "msedgewebview2": "Edge WebView (msedgewebview2)",
        "ms-teams": "Teams", "chrome": "Chrome", "opera": "Opera", "claude": "Claude", "code": "VS Code (code)",
        "qtwebengineprocess": "Vortis HUD (QtWebEngineProcess)", "system": "System", "explorer": "Explorer", "dwm": "dwm"}


def cpu(sample: float = SAMPLE_S) -> float:
    return float(psutil.cpu_percent(interval=sample))


def memory() -> dict:
    m = psutil.virtual_memory()
    return {"percent": m.percent, "used": m.used / GB, "total": m.total / GB, "free": m.available / GB}


def disks() -> list[dict]:
    out = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype or "remote" in part.opts:
            continue
        if os.name == "nt" and not _is_local(part.mountpoint):
            continue
        try:
            use = shutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        if use.total:
            out.append({"name": part.mountpoint.rstrip("\\/").rstrip(":") or "/", "free": use.free / GB, "total": use.total / GB,
                        "percent": 100 * (use.total - use.free) / use.total})
    return out


def _is_local(mount: str) -> bool:
    import ctypes

    if ctypes.windll.kernel32.GetDriveTypeW(mount) != 3:
        return False
    label = ctypes.create_unicode_buffer(261)
    ctypes.windll.kernel32.GetVolumeInformationW(mount, label, 261, None, None, None, None, 0)
    return "google drive" not in label.value.lower()


def battery() -> dict | None:
    b = psutil.sensors_battery()
    if b is None:
        return None
    left = b.secsleft if isinstance(b.secsleft, int) and 0 < b.secsleft < 48 * 3600 else None
    return {"percent": round(b.percent), "plugged": bool(b.power_plugged), "minutes": left / 60 if left and not b.power_plugged else None}


def temperature() -> float | None:
    if os.name != "nt":
        rows = [t.current for group in (getattr(psutil, "sensors_temperatures", dict)() or {}).values() for t in group]
        return max(rows) if rows else None
    try:
        import win32pdh

        query = win32pdh.OpenQuery()
        try:
            handle = win32pdh.AddEnglishCounter(query, r"\Thermal Zone Information(*)\Temperature")
            win32pdh.CollectQueryData(query)
            rows = win32pdh.GetFormattedCounterArray(handle, win32pdh.PDH_FMT_DOUBLE)
        finally:
            win32pdh.CloseQuery(query)
    except Exception:
        return None
    zones = {str(name).lower(): value - 273.15 for name, value in dict(rows).items() if 5 < value - 273.15 < 125}
    named = [v for n, v in zones.items() if "cpu" in n]
    return max(named or zones.values(), default=None)


def _reach(host) -> bool:
    try:
        with socket.create_connection(host, timeout=NET_TIMEOUT):
            return True
    except OSError:
        return False


def online() -> bool:
    pool = ThreadPoolExecutor(len(HOSTS))
    try:
        waiting = [pool.submit(_reach, h) for h in HOSTS]
        end = time.monotonic() + NET_TIMEOUT + 0.3
        while time.monotonic() < end:
            if any(f.done() and f.result() for f in waiting):
                return True
            if all(f.done() for f in waiting):
                return False
            time.sleep(0.02)
        return False
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def network_name() -> str:
    up = {n for n, s in psutil.net_if_stats().items() if s.isup}
    for name, rows in psutil.net_if_addrs().items():
        if name in up and any(a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")) for a in rows):
            low = name.lower()
            if "wi-fi" in low or "wlan" in low or "wireless" in low:
                return "Wi-Fi"
    for name in up:
        if "ethernet" in name.lower() and "vethernet" not in name.lower():
            return "mrežni kabl"
    return ""


def uptime_minutes() -> float:
    return (time.time() - psutil.boot_time()) / 60


def started_at() -> datetime:
    return datetime.now() - timedelta(minutes=uptime_minutes())


def process_count() -> int:
    return len(psutil.pids())


def _clean(name: str) -> str:
    low = name.lower()
    return name[:-4] if low.endswith(".exe") else name


def nice(name: str) -> str:
    return NICE.get(name.lower(), name)


def top_cpu(sample: float = TOP_SAMPLE_S) -> list[tuple[str, float]]:
    before = {(pid, name): spent for pid, name, spent, _ in procsnap.processes()}
    start = time.perf_counter()
    time.sleep(sample)
    after = procsnap.processes()
    span = (time.perf_counter() - start) * (psutil.cpu_count() or 1)
    total: dict[str, float] = {}
    for pid, name, spent, _ in after:
        if pid == 0 or name.lower() in IDLE or (pid, name) not in before:
            continue
        key = _clean(name)
        total[key] = total.get(key, 0.0) + max(0.0, spent - before[(pid, name)])
    return sorted(((n, 100 * v / span) for n, v in total.items()), key=lambda r: -r[1])


def top_memory() -> list[tuple[str, float]]:
    total: dict[str, float] = {}
    for pid, name, _, size in procsnap.processes():
        if pid and name.lower() not in IDLE:
            total[_clean(name)] = total.get(_clean(name), 0.0) + size / GB
    return sorted(total.items(), key=lambda r: -r[1])


def _git(*args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8", timeout=5,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


_version: dict = {}


def version() -> dict:
    if not _version:
        _version.update(branch=_git("branch", "--show-current"), commit=_git("rev-parse", "--short=7", "HEAD"),
                        day=_git("log", "-1", "--format=%cd", "--date=format:%d.%m.%Y."))
    return dict(_version)
