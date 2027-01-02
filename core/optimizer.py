from __future__ import annotations

import json
import os
import platform
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from core.files import atomic_write

STORE = Path.home() / ".vortis" / "optimizer.json"
SAMPLE_SECONDS = 30.0
WINDOW = 10
SPEAK_COOLDOWN = 45 * 60.0
REPEAT_AFTER = 6 * 3600.0
MIN_IDLE = 120.0
SLOW_EVERY = 3600.0
FIRST_SLOW = 600.0
TOKEN_DAY_LIMIT = 400_000
IGNORED = {"system idle process", "idle", "system", "registry", "memory compression", "secure system"}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "chrome", "msedge", "firefox"}


@dataclass
class Finding:
    id: str
    title: str
    detail: str
    fix: list[str]
    severity: int = 2
    area: str = "system"
    evidence: dict = field(default_factory=dict)
    first: float = 0.0
    last: float = 0.0
    spoken: float = 0.0

    def line(self) -> str:
        return f"{self.title}: {self.detail}"


class Sampler:
    def __init__(self, psutil_module=None, snapshot=None, clock=time.monotonic):
        if psutil_module is None:
            import psutil as psutil_module
        self.ps = psutil_module
        if snapshot is None:
            from core import procsnap

            snapshot = lambda: procsnap.processes(self.ps)
        self.snapshot = snapshot
        self.clock = clock
        self.seen: dict[int, float] = {}
        self.at = 0.0
        self.cpu = deque(maxlen=WINDOW)
        self.ram = deque(maxlen=WINDOW)
        self.top_cpu: deque = deque(maxlen=WINDOW)
        self.top_ram: list[tuple[str, float]] = []
        self.browser_mb = 0.0
        self.ollama_mb = 0.0
        self.battery = None
        self.cores = max(1, self.ps.cpu_count() or 1)
        self.ps.cpu_percent(None)

    def sample(self) -> None:
        ps = self.ps
        self.cpu.append(ps.cpu_percent(None))
        vm = ps.virtual_memory()
        self.ram.append(vm.percent)
        now = self.clock()
        span = now - self.at if self.at else 0.0
        seen, usage, mem = {}, {}, {}
        browser, ollama = 0.0, 0.0
        for pid, name, cpu_s, rss in self.snapshot():
            seen[pid] = cpu_s
            if name.lower() in IGNORED:
                continue
            before = self.seen.get(pid)
            share = 0.0
            if before is not None and span > 0:
                share = max(0.0, cpu_s - before) / span * 100.0 / self.cores
            mb = rss / 1048576.0
            usage[name] = usage.get(name, 0.0) + share
            mem[name] = mem.get(name, 0.0) + mb
            low = name.lower()
            if low in BROWSERS:
                browser += mb
            if low.startswith("ollama"):
                ollama += mb
        self.seen, self.at = seen, now
        self.top_cpu.append(usage)
        self.top_ram = sorted(mem.items(), key=lambda kv: -kv[1])[:8]
        self.browser_mb, self.ollama_mb = browser, ollama
        try:
            self.battery = ps.sensors_battery()
        except Exception:
            self.battery = None

    def hogs(self, threshold: float = 40.0, need: int = WINDOW) -> list[tuple[str, float]]:
        if len(self.top_cpu) < need:
            return []
        names = set().union(*self.top_cpu)
        out = []
        for n in names:
            vals = [s.get(n, 0.0) for s in self.top_cpu]
            avg = sum(vals) / len(vals)
            if avg >= threshold and min(vals) >= threshold * 0.5:
                out.append((n, avg))
        return sorted(out, key=lambda kv: -kv[1])


def _folder_size(path: Path, limit: int = 60_000, older_than: float = 0.0) -> tuple[float, int]:
    total, count, seen = 0, 0, 0
    now = time.time()
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                seen += 1
                if seen > limit:
                    return total / 1073741824.0, count
                try:
                    st = os.stat(os.path.join(root, f))
                except OSError:
                    continue
                if older_than and now - st.st_mtime < older_than:
                    continue
                total += st.st_size
                count += 1
    except OSError:
        pass
    return total / 1073741824.0, count


def _startup_count() -> int:
    if sys.platform != "win32":
        return 0
    n = 0
    try:
        import winreg

        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
                          (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    n += winreg.QueryInfoKey(k)[1]
            except OSError:
                pass
    except ImportError:
        return 0
    folder = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup"
    if folder.is_dir():
        n += sum(1 for p in folder.iterdir() if p.suffix.lower() in (".lnk", ".exe", ".bat", ".cmd"))
    return n


def check_fast(s: Sampler, now: float) -> list[Finding]:
    out = []
    for name, avg in s.hogs()[:2]:
        out.append(Finding(f"cpu:{name.lower()}", f"{name} keeps the processor busy",
                           f"{name} has used about {avg:.0f} percent of the whole CPU for the last "
                           f"{int(WINDOW * SAMPLE_SECONDS / 60)} minutes.",
                           [f"Check whether {name} is still doing something you need.",
                            f"Close it or restart it if it is stuck; in Task Manager, end {name}.",
                            "If it is a background updater or sync, pause it while you work."],
                           3 if avg >= 70 else 2, "cpu", {"process": name, "cpu_percent": round(avg, 1)}))
    if len(s.ram) == WINDOW and min(s.ram) >= 88:
        top = ", ".join(f"{n} {mb / 1024:.1f} GB" for n, mb in s.top_ram[:3])
        out.append(Finding("ram:pressure", "Memory is almost full",
                           f"RAM has stayed above 88 percent for {int(WINDOW * SAMPLE_SECONDS / 60)} minutes. "
                           f"Largest: {top}.",
                           ["Close the largest program you do not need right now.",
                            "Close browser tabs you are not using.",
                            "If Ollama holds a model you are not using, unload it (ollama stop <model>)."],
                           3, "memory", {"ram_percent": round(sum(s.ram) / len(s.ram), 1), "top": s.top_ram[:3]}))
    if s.browser_mb >= 3500:
        out.append(Finding("ram:browser", "The browser holds a lot of memory",
                           f"Browsers use about {s.browser_mb / 1024:.1f} GB of RAM together.",
                           ["Close tabs you do not need or turn on tab sleeping (Edge: Settings, System and "
                            "performance, Efficiency mode).", "Disable extensions you do not use."],
                           2, "memory", {"browser_gb": round(s.browser_mb / 1024, 2)}))
    if s.ollama_mb >= 3500:
        out.append(Finding("ram:ollama", "A local model is loaded in memory",
                           f"Ollama keeps about {s.ollama_mb / 1024:.1f} GB in RAM.",
                           ["If you are not using it, unload it: ollama stop <model>.",
                            "Set OLLAMA_KEEP_ALIVE=5m so it unloads itself after five idle minutes."],
                           1, "memory", {"ollama_gb": round(s.ollama_mb / 1024, 2)}))
    b = s.battery
    if b is not None and not b.power_plugged and b.percent <= 25:
        hog = s.hogs(25.0, 3)
        extra = f" {hog[0][0]} is the biggest consumer." if hog else ""
        out.append(Finding("power:battery", "Battery is low and running on battery",
                           f"Battery at {b.percent:.0f} percent.{extra}",
                           ["Plug in the charger.", "Turn on Energy saver in Windows settings.",
                            "Lower screen brightness and close heavy programs."],
                           2, "power", {"battery": b.percent}))
    for f in out:
        f.first = f.last = now
    return out


def check_slow(now: float, ps=None, home: Path | None = None) -> list[Finding]:
    if ps is None:
        import psutil as ps
    given = home is not None
    home = home or Path.home()
    out = []
    root = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
    try:
        du = ps.disk_usage(root)
        free_gb = du.free / 1073741824.0
        if free_gb < 15 or du.percent > 90:
            out.append(Finding("disk:low", "The system disk is nearly full",
                               f"Only {free_gb:.1f} GB free on {root} ({100 - du.percent:.0f} percent).",
                               ["Run Disk Cleanup or Settings, System, Storage, Cleanup recommendations.",
                                "Empty the Recycle Bin and clear Temp files.",
                                "Move large videos or old projects to another drive."],
                               3 if free_gb < 6 else 2, "disk", {"free_gb": round(free_gb, 1)}))
    except Exception:
        pass
    temp = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp")
    size, count = _folder_size(temp, older_than=7 * 86400)
    if size >= 2.0:
        out.append(Finding("disk:temp", "Old temporary files take space",
                           f"{size:.1f} GB in {count} temporary files older than a week in {temp}.",
                           ["Settings, System, Storage, Temporary files, then remove them.",
                            "Or run cleanmgr and tick Temporary files."], 1, "disk",
                           {"temp_gb": round(size, 2), "files": count}))
    from core.user_dirs import folder
    dl = home / "Downloads" if given else folder("downloads")
    if dl.is_dir():
        inst, n = 0.0, 0
        try:
            for p in dl.iterdir():
                if p.suffix.lower() in (".exe", ".msi", ".zip", ".iso") and p.is_file():
                    st = p.stat()
                    if now - st.st_mtime > 30 * 86400:
                        inst += st.st_size / 1073741824.0
                        n += 1
        except OSError:
            pass
        if inst >= 2.0:
            out.append(Finding("disk:downloads", "Old installers in Downloads",
                               f"{n} installers and archives older than a month take {inst:.1f} GB in Downloads.",
                               ["Delete installers of programs you already installed.",
                                "Keep only archives you still need, or move them to another drive."],
                               1, "disk", {"installers_gb": round(inst, 2), "files": n}))
    starts = _startup_count()
    if starts > 12:
        out.append(Finding("boot:startup", "Many programs start with Windows",
                           f"{starts} programs are set to start automatically.",
                           ["Task Manager, Startup apps: disable what you do not need at login."],
                           1, "startup", {"startup_items": starts}))
    try:
        up_days = (now - ps.boot_time()) / 86400.0
        if up_days > 7:
            out.append(Finding("boot:uptime", "The PC has not restarted for a long time",
                               f"It has been running for {up_days:.0f} days without a restart.",
                               ["Restart when convenient: it clears memory leaks and finishes updates."],
                               1, "system", {"uptime_days": round(up_days, 1)}))
    except Exception:
        pass
    try:
        from core import usage

        total = sum(usage.today().values())
        if total > TOKEN_DAY_LIMIT:
            out.append(Finding("vortis:tokens", "Claude usage is high today",
                               f"About {total:,} tokens in the last 24 hours (Sonnet equivalents).",
                               ["Keep routine questions on the fast model; ask for deep thinking only when needed.",
                                "Say 'claude usage' to see which feature spent the most."],
                               2, "vortis", {"tokens_24h": total}))
    except Exception:
        pass
    for f in out:
        f.first = f.last = now
    return out


class Optimizer:
    def __init__(self, sampler: Sampler | None = None, store: Path = STORE,
                 ready: Callable[[], bool] = lambda: False, idle: Callable[[], float] = lambda: 0.0,
                 prompt: Callable[[str], None] = lambda text: None, log: Callable[[str], None] = print,
                 clock: Callable[[], float] = time.time):
        self.sampler = sampler
        self.store = store
        self.ready, self.idle, self.prompt, self.log, self.clock = ready, idle, prompt, log, clock
        self.findings: dict[str, Finding] = {}
        self.dismissed: dict[str, float] = {}
        self.enabled = True
        self.voice = True
        self.last_spoken = 0.0
        self.last_slow = self.clock() - SLOW_EVERY + FIRST_SLOW
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
        except Exception:
            return
        self.enabled = bool(data.get("enabled", True))
        self.voice = bool(data.get("voice", True))
        self.dismissed = {k: float(v) for k, v in (data.get("dismissed") or {}).items()}
        for raw in data.get("findings") or []:
            try:
                f = Finding(**raw)
                self.findings[f.id] = f
            except TypeError:
                continue

    def save(self) -> None:
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                data = {"enabled": self.enabled, "voice": self.voice, "dismissed": self.dismissed,
                        "findings": [asdict(f) for f in self.findings.values()]}
            atomic_write(self.store, json.dumps(data, indent=1))
        except Exception as e:
            self.log(f"[Optimizer] could not save: {e}")

    def merge(self, found: list[Finding], kinds: set[str]) -> list[Finding]:
        now = self.clock()
        new = []
        with self.lock:
            ids = {f.id for f in found}
            for fid in [k for k, f in self.findings.items() if f.area in kinds and k not in ids]:
                self.findings.pop(fid, None)
            for f in found:
                old = self.findings.get(f.id)
                if old:
                    f.first, f.spoken = old.first, old.spoken
                else:
                    new.append(f)
                f.last = now
                self.findings[f.id] = f
            self.dismissed = {k: v for k, v in self.dismissed.items() if v > now}
        return new

    def active(self) -> list[Finding]:
        with self.lock:
            items = [f for f in self.findings.values() if f.id not in self.dismissed]
        return sorted(items, key=lambda f: (-f.severity, f.first))

    def scan(self, slow: bool = True) -> list[Finding]:
        if self.sampler is None:
            self.sampler = Sampler()
        self.sampler.sample()
        self.merge(check_fast(self.sampler, self.clock()), {"cpu", "memory", "power"})
        if slow:
            self.merge(check_slow(self.clock()), {"disk", "startup", "system", "vortis"})
            self.last_slow = self.clock()
        self.save()
        return self.active()

    def dismiss(self, fid: str, days: float = 7.0) -> bool:
        with self.lock:
            if fid not in self.findings:
                return False
            self.dismissed[fid] = self.clock() + days * 86400.0
        self.save()
        return True

    def next_to_say(self) -> Finding | None:
        now = self.clock()
        if not self.voice or now - self.last_spoken < SPEAK_COOLDOWN:
            return None
        for f in self.active():
            if f.severity >= 2 and (not f.spoken or now - f.spoken > REPEAT_AFTER):
                return f
        return None

    def maybe_speak(self) -> Finding | None:
        try:
            from core import hold

            from core import read_aloud

            if hold.active() or read_aloud.current():
                return None
        except Exception:
            pass
        if not self.ready() or self.idle() < MIN_IDLE:
            return None
        f = self.next_to_say()
        if not f:
            return None
        now = self.clock()
        f.spoken, self.last_spoken = now, now
        self.save()
        self.prompt(
            "[Optimizer] I noticed something that could be better. Tell the user in one or two short "
            f"sentences in their language and offer to help or to make an optimization report: {f.line()} "
            f"Best fix: {f.fix[0] if f.fix else ''} Do not call any tool unless the user asks.")
        return f

    def _loop(self) -> None:
        from core.sleep_mode import AWAKE

        while not self.stop_flag.wait(SAMPLE_SECONDS):
            if not self.enabled or not AWAKE.is_set():
                continue
            try:
                slow = self.clock() - self.last_slow >= SLOW_EVERY and self.idle() >= MIN_IDLE
                self.scan(slow)
                self.maybe_speak()
            except Exception as e:
                self.log(f"[Optimizer] {e}")

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="optimizer")
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()

    def snapshot(self) -> dict:
        s = self.sampler
        info = {"computer": platform.node(), "system": f"{platform.system()} {platform.release()}",
                "processor": platform.processor() or platform.machine()}
        if s:
            info["cpu_now"] = f"{s.cpu[-1]:.0f}%" if s.cpu else "-"
            info["ram_now"] = f"{s.ram[-1]:.0f}%" if s.ram else "-"
            info["top_memory"] = ", ".join(f"{n} {mb / 1024:.1f} GB" for n, mb in s.top_ram[:5])
        return info

    def report_md(self, extra: str = "") -> str:
        items = self.active()
        when = time.strftime("%d.%m.%Y. %H:%M", time.localtime(self.clock()))
        level = {3: "high", 2: "medium", 1: "low"}
        md = [f"# Optimization report", "",
              f"Made {when}. {len(items)} thing(s) could be better on this computer and in Vortis.", ""]
        if items:
            md += ["## Summary", "", "| # | Area | Priority | Finding |", "|---|---|---|---|"]
            md += [f"| {i} | {f.area} | {level.get(f.severity, f.severity)} | {f.title} |"
                   for i, f in enumerate(items, 1)]
            md.append("")
            for i, f in enumerate(items, 1):
                md += [f"## {i}. {f.title}", "", f.detail, "", "What to do:", ""]
                md += [f"{k}. {step}" for k, step in enumerate(f.fix, 1)]
                ev = ", ".join(f"{k} {v}" for k, v in f.evidence.items() if not isinstance(v, (list, dict)))
                if ev:
                    md += ["", f"Measured: {ev}."]
                md.append("")
        else:
            md += ["Nothing needs attention right now.", ""]
        if extra:
            md += ["## Analysis", "", extra.strip(), ""]
        md += ["## System snapshot", "", "| Item | Value |", "|---|---|"]
        md += [f"| {k.replace('_', ' ')} | {v} |" for k, v in self.snapshot().items()]
        return "\n".join(md) + "\n"


_opt: Optimizer | None = None
_lock = threading.Lock()


def get() -> Optimizer:
    global _opt
    with _lock:
        if _opt is None:
            _opt = Optimizer()
        return _opt


def start(ready: Callable[[], bool], idle: Callable[[], float], prompt: Callable[[str], None],
          log: Callable[[str], None] = print) -> Optimizer:
    o = get()
    o.ready, o.idle, o.prompt, o.log = ready, idle, prompt, log
    o.start()
    return o
