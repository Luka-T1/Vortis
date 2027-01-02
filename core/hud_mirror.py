"""The reactor HUD for the TV and the phone: the same page the window shows,
served on the local network and kept live with server-sent events."""
from __future__ import annotations

import json
import mimetypes
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

from core.files import atomic_write
from core.hud_state import STATE, HudState

PORT = 8766
BEAT_S = 10.0               # a page that is gone is noticed within this long
POLL_S = 10.0
PAGE = Path(__file__).resolve().parent.parent / "gui" / "web_hud" / "hud.html"
KEY_FILE = Path.home() / ".vortis" / "hud_key"
IMAGES: dict = {}
code_source: Callable | None = None


def access_key() -> str:
    try:
        key = KEY_FILE.read_text(encoding="utf-8").strip()
        if len(key) >= 8:
            return key
    except OSError:
        pass
    key = secrets.token_urlsafe(9)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(KEY_FILE, key)
    return key


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class _Handler(BaseHTTPRequestHandler):
    server_version = "Vortis"
    state: HudState = STATE
    key = ""

    def log_message(self, *_):
        pass

    def _allowed(self) -> bool:
        q = parse_qs(urlparse(self.path).query)
        ok = secrets.compare_digest((q.get("k") or [""])[0].encode(), self.key.encode())
        if ok:
            self.server.seen[self.client_address[0]] = time.monotonic()
        return ok

    def _send(self, code: int, body: bytes, ctype: str, cors: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if not self._allowed():
            self._send(403, b"Vortis: missing key", "text/plain; charset=utf-8")
            return
        if path in ("/", "/hud"):
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path in ("/events", "/hud/events"):
            self._events()
        elif path == "/tv":
            self._send(200, (PAGE.parent / "tv_code.html").read_bytes(), "text/html; charset=utf-8")
        elif path in ("/tv/state", "/tv/frame"):
            self._code_tv(path)
        elif path == "/holo/mesh":
            from core.inventor import mesh

            body = mesh.current()
            if body:
                self._send(200, body, "application/json", True)
            else:
                self._send(404, b"", "text/plain")
        elif path == "/vendor/three.min.js":
            self._send(200, (PAGE.parent / "vendor" / "three.min.js").read_bytes(),
                       "application/javascript", True)
        elif path == "/lab/state":
            from core import lab

            sid = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
            self._send(200, json.dumps(lab.state(sid)).encode("utf-8"), "application/json", True)
        elif path.startswith("/img/"):
            f = IMAGES.get(path[5:])
            if f and f.is_file():
                self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            else:
                self._send(404, b"", "text/plain")
        else:
            self._send(404, b"", "text/plain")

    def _code_tv(self, path: str) -> None:
        if code_source is None:
            self._send(404, b"", "text/plain")
            return
        board, camera = code_source()
        try:
            seen = int((parse_qs(urlparse(self.path).query).get("v") or ["-1"])[0])
        except ValueError:
            seen = -1
        try:
            if path == "/tv/state":
                self._send(200, board.wait(seen, POLL_S), "application/json")
                return
            version, frame = camera.wait(seen, POLL_S)
            self.send_response(200 if frame else 204)
            self.send_header("X-Version", str(version))
            self.send_header("Cache-Control", "no-store")
            if frame:
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
            self.end_headers()
            self.wfile.write(frame)
        except OSError:
            pass                                # the TV closed the page

    def do_POST(self):
        path = urlparse(self.path).path
        if self._allowed() and path == "/lab/telemetry":
            self._lab_post()
            return
        if not self._allowed() or path not in ("/action", "/hud/action"):
            self._send(403, b"", "text/plain")
            return
        size = min(int(self.headers.get("Content-Length") or 0), 4096)
        try:
            payload = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            payload["source"] = "remote"
            self.state.action(payload)
        self._send(204, b"", "text/plain")

    def _lab_post(self) -> None:
        from core import lab

        size = min(int(self.headers.get("Content-Length") or 0), 8192)
        try:
            payload = json.loads(self.rfile.read(size) or b"{}")
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            lab.receive(payload)
        self._send(204, b"", "text/plain", True)

    def _events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        me = self.client_address[0]
        with self.server.lock:
            self.server.hosts.append(me)
        from core import sensors

        if _MIRROR is not None:
            # A TV or phone is showing the HUD (and the camera backdrop on it).
            sensors.start("hud mirror", "screen", stop=_MIRROR.stop)
        seen = -1
        beat = time.monotonic()
        try:
            while not self.server.closing:
                version, body = self.state.snapshot()
                if version == seen and time.monotonic() - beat > BEAT_S:
                    beat = time.monotonic()
                    self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
                if version != seen:
                    seen, beat = version, time.monotonic()
                    self.wfile.write(b"data: " + body.encode("utf-8") + b"\n\n")
                    self.wfile.flush()
                self.state.wait(seen, 0.25)
        except (BrokenPipeError, ConnectionError, OSError):
            pass
        finally:
            with self.server.lock:
                self.server.hosts.remove(me)
                last = not self.server.hosts
            if last:
                sensors.stop("hud mirror")


class _Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class HudMirror:
    def __init__(self, port: int = PORT, state: HudState = STATE):
        self.port = port
        self.state = state
        self.key = access_key()
        self._server: Optional[ThreadingHTTPServer] = None

    @property
    def viewers(self) -> int:
        return len(self._server.hosts) if self._server else 0

    def viewing(self, host: str) -> int:
        """How many HUD pages this address has open right now."""
        return self._server.hosts.count(host) if self._server else 0

    def last_seen(self, host: str) -> float:
        """time.monotonic() of the last request from this address, 0 for never."""
        return self._server.seen.get(host, 0.0) if self._server else 0.0

    def url(self, host: str = "") -> str:
        return f"http://{host or local_ip()}:{self.port}/?k={self.key}"

    def code_url(self) -> str:
        return f"http://{local_ip()}:{self.port}/tv?k={self.key}"

    def publish(self, path: str) -> str:
        token = secrets.token_urlsafe(8)
        IMAGES[token] = Path(path)
        while len(IMAGES) > 32:
            IMAGES.pop(next(iter(IMAGES)))
        return token

    def start(self) -> bool:
        if self._server:
            return True
        handler = type("Handler", (_Handler,), {"state": self.state, "key": self.key})
        try:
            server = _Server(("0.0.0.0", self.port), handler)
        except OSError as e:
            print(f"[HUD] mirror port {self.port}: {e}")
            return False
        server.daemon_threads = True
        server.hosts = []
        server.seen = {}
        server.lock = threading.Lock()
        server.closing = False
        self._server = server
        threading.Thread(target=server.serve_forever, daemon=True, name="hud-mirror").start()
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        from core import sensors

        sensors.stop("hud mirror")
        if server:
            server.closing = True
            server.shutdown()
            server.server_close()


_MIRROR: Optional[HudMirror] = None


def mirror() -> HudMirror:
    global _MIRROR
    if _MIRROR is None:
        _MIRROR = HudMirror()
    _MIRROR.start()
    return _MIRROR
