"""One rotating log for every run: start line, crashes from any thread, native faults and a normal exit line.

A run that ends without the "EXIT" line did not close on purpose."""
from __future__ import annotations

import atexit
import faulthandler
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
KEEP = 5
NAME = "vortis.log"
FAULT = "vortis-fault.log"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_SECRET = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abp]-[A-Za-z0-9\-]{10,}"
    r"|\b[A-Za-z0-9_\-]{23,28}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{16,}|(?i:(?:api[_-]?key|token|secret|password|hud_key)\s*[=:]\s*)[^\s,;'\"}]{6,})")


_URL_QUERY = re.compile(r"(https?://[^\s?#]+)\?\S*")
_ARG_KEYS = re.compile(r"'(\w+)':")
_RULES = (
    (re.compile(r"^(\[JARVIS\] 🔧 \S+)  (?!args\()(\{.*)$", re.M | re.S),
     lambda m: f"{m.group(1)} {_args_from_repr(m.group(2))}"),
    (re.compile(r"^(\[JARVIS\] 📤 \S+ \(\d+ ms\) → )(?!ok\b|error\b)(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}[hidden] chars={len(m.group(2).rstrip())}"),
    (re.compile(r"^(\[WebSearch\] 🔍 mode='\w+'\s+)query=(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}query_chars={len(m.group(2).rstrip())}"),
    (re.compile(r"^(\[WebSearch\] (?:search|news|text): )(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}chars={len(m.group(2).rstrip())}"),
    (re.compile(r"^(\[Browser\] )(?!status=)(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}chars={len(m.group(2).rstrip())}"),
    (re.compile(r"^(\[Memory\] 💾 save_memory: \S+ = )(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}[hidden] chars={len(m.group(2).rstrip())}"),
    (re.compile(r"^(\[Memory\] 📝 Session saved \([^)]*\): )(.*)$", re.M | re.S),
     lambda m: f"{m.group(1)}chars={len(m.group(2).rstrip())}"),
)


def _args_from_repr(text: str) -> str:
    import ast

    try:
        data = ast.literal_eval(text.strip())
        if isinstance(data, dict):
            return "args(" + ", ".join(f"{k}={_size(v)}" for k, v in data.items()) + ")"
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        pass
    keys = _ARG_KEYS.findall(text)
    return "args(" + ", ".join(keys) + f") chars={len(text.rstrip())}"


def _size(value) -> str:
    if isinstance(value, (str, bytes)):
        return str(len(value))
    if isinstance(value, (list, tuple, dict, set)):
        return f"{len(value)}x"
    return type(value).__name__


def tool_call_line(name: str, args: dict) -> str:
    return f"[JARVIS] 🔧 {name} " + _args_from_repr(repr(dict(args)))


def tool_result_line(name: str, ms: float, result, ok: bool) -> str:
    text = str(result)
    if ok:
        return f"[JARVIS] 📤 {name} ({ms:.0f} ms) → ok chars={len(text)}"
    head = redact(" ".join(text.split()))[:120]
    return f"[JARVIS] 📤 {name} ({ms:.0f} ms) → error chars={len(text)} {head}"


def scrub(text: str) -> str:
    for rule, repl in _RULES:
        text = rule.sub(repl, text)
    return _URL_QUERY.sub(r"\1?[query]", text)


def redact(text: str) -> str:
    return _SECRET.sub("[redacted]", text)


def log_dir() -> Path:
    return Path.home() / ".vortis" / "logs"


def rotate(path: Path, keep: int = KEEP) -> None:
    for i in range(keep - 1, 0, -1):
        src = path.with_name(f"{path.name}.{i}")
        if src.exists():
            try:
                os.replace(src, path.with_name(f"{path.name}.{i + 1}"))
            except OSError:
                pass
    try:
        os.replace(path, path.with_name(f"{path.name}.1"))
    except OSError:
        pass


class RotatingStream:
    def __init__(self, path: Path, max_bytes: int = MAX_BYTES, keep: int = KEEP):
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.keep = keep
        self._lock = threading.RLock()
        self._file = None
        self._size = 0
        self._open()

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size >= self.max_bytes:
            rotate(self.path, self.keep)
        self._file = open(self.path, "a", encoding="utf-8", errors="replace", buffering=1)
        self._size = self.path.stat().st_size

    def write(self, data) -> int:
        if not data:
            return 0
        text = redact(scrub(str(data)))
        with self._lock:
            if self._file is None:
                return len(data)
            try:
                if self._size + len(text) > self.max_bytes:
                    self._file.close()
                    rotate(self.path, self.keep)
                    self._file = open(self.path, "a", encoding="utf-8", errors="replace", buffering=1)
                    self._size = 0
                self._file.write(text)
                self._size += len(text.encode("utf-8", "replace"))
            except (OSError, ValueError):
                pass
        return len(data)

    def flush(self) -> None:
        with self._lock:
            try:
                if self._file is not None:
                    self._file.flush()
            except (OSError, ValueError):
                pass

    def close(self) -> None:
        with self._lock:
            try:
                if self._file is not None:
                    self._file.close()
            except OSError:
                pass
            self._file = None

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    @property
    def encoding(self) -> str:
        return "utf-8"


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=5, creationflags=FLAGS)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def describe_run(root: Path) -> str:
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    commit = _git(root, "rev-parse", "--short", "HEAD") or "unknown"
    return f"pid={os.getpid()} branch={branch} commit={commit} python={sys.version.split()[0]}"


def _stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class RunLog:
    def __init__(self, directory: Path | None = None, max_bytes: int = MAX_BYTES):
        self.dir = Path(directory) if directory else log_dir()
        self.stream = RotatingStream(self.dir / NAME, max_bytes)
        self.fault_path = self.dir / FAULT
        self._fault = None
        self._closed = False
        self._saved: dict = {}

    def line(self, text: str) -> None:
        self.stream.write(f"{_stamp()} {text}\n")

    def merge_previous_fault(self) -> None:
        try:
            if self.fault_path.exists() and self.fault_path.stat().st_size > 0:
                body = self.fault_path.read_text(encoding="utf-8", errors="replace").strip()
                self.line("PREVIOUS RUN NATIVE FAULT")
                self.stream.write(redact(body)[:20000] + "\n")
            self.fault_path.write_text("", encoding="utf-8")
        except OSError:
            pass

    def enable_faulthandler(self) -> None:
        try:
            self._fault = open(self.fault_path, "a", encoding="utf-8", errors="replace")
            faulthandler.enable(file=self._fault, all_threads=True)
        except (OSError, RuntimeError, ValueError):
            self._fault = None

    def _on_main(self, kind, value, tb) -> None:
        import traceback

        self.line(f"UNCAUGHT main thread {kind.__name__}: {value}")
        self.stream.write(redact("".join(traceback.format_exception(kind, value, tb))))

    def _on_thread(self, args) -> None:
        import traceback

        name = args.thread.name if args.thread else "thread"
        self.line(f"UNCAUGHT thread {name} {args.exc_type.__name__}: {args.exc_value}")
        self.stream.write(redact("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))))

    def _on_unraisable(self, args) -> None:
        self.line(f"UNRAISABLE {args.exc_type.__name__ if args.exc_type else '?'}: {args.exc_value} in {args.object!r}"[:600])

    def install_hooks(self) -> None:
        prev_main, prev_thread, prev_unr = sys.excepthook, threading.excepthook, sys.unraisablehook

        def main_hook(kind, value, tb):
            self._on_main(kind, value, tb)
            prev_main(kind, value, tb)

        def thread_hook(args):
            self._on_thread(args)
            prev_thread(args)

        def unraisable(args):
            self._on_unraisable(args)
            prev_unr(args)

        self._saved = {"main": prev_main, "thread": prev_thread, "unr": prev_unr}
        sys.excepthook = main_hook
        threading.excepthook = thread_hook
        sys.unraisablehook = unraisable

    def install_qt(self) -> None:
        try:
            from PyQt6.QtCore import QtMsgType, qInstallMessageHandler
        except Exception:
            return
        names = {QtMsgType.QtWarningMsg: "WARNING", QtMsgType.QtCriticalMsg: "CRITICAL", QtMsgType.QtFatalMsg: "FATAL"}

        def handler(kind, context, message):
            level = names.get(kind)
            if level:
                self.line(f"QT {level} {message}"[:600])

        self._qt_handler = handler
        qInstallMessageHandler(handler)

    def exit_line(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.line("EXIT normal")
        self.stream.flush()

    def start(self, root: Path) -> None:
        self.merge_previous_fault()
        self.line(f"START {describe_run(Path(root))}")
        self.enable_faulthandler()
        self.install_hooks()
        atexit.register(self.exit_line)


_active: list = [None]


def start(root: Path, redirect: bool = True) -> RunLog:
    if _active[0] is not None:
        return _active[0]
    run = RunLog()
    if redirect:
        sys.stdout = sys.stderr = run.stream
    run.start(root)
    run.install_qt()
    _active[0] = run
    return run


def note(text: str) -> None:
    run = _active[0]
    if run is not None:
        run.line(text)
