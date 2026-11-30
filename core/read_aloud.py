from __future__ import annotations

import asyncio
import html
import queue
import re
import threading
from pathlib import Path
from typing import Callable

MAX_CHUNK = 420
CONFIRM_ABOVE = 15000
TEXT_TYPES = {".txt", ".md", ".markdown", ".csv", ".log", ".json", ".py", ".rst"}


def text_of(path: str | Path, limit: int = 400_000) -> str:
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"{p} does not exist")
    ext = p.suffix.lower()
    if ext == ".pdf":
        try:
            import pdfplumber

            with pdfplumber.open(str(p)) as pdf:
                text = "\n\n".join((pg.extract_text() or "") for pg in pdf.pages)
        except ImportError:
            import PyPDF2

            with p.open("rb") as f:
                text = "\n\n".join((pg.extract_text() or "") for pg in PyPDF2.PdfReader(f).pages)
    elif ext == ".docx":
        from docx import Document

        text = "\n\n".join(par.text for par in Document(str(p)).paragraphs)
    elif ext in (".html", ".htm"):
        text = strip_html(p.read_text(encoding="utf-8", errors="replace"))
    elif ext == ".pptx":
        from pptx import Presentation

        parts = []
        for slide in Presentation(str(p)).slides:
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text)
        text = "\n\n".join(parts)
    else:
        text = p.read_text(encoding="utf-8", errors="replace")
    return text[:limit]


def strip_html(raw: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw or "", flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return html.unescape(re.sub(r"[ \t]+", " ", t))


def speakable(line: str) -> str:
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"```.*?```", " ", s, flags=re.S)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"^\s*(#{1,6}|[-*+]|\d+[.)]|>)\s+", "", s)
    s = re.sub(r"[*_`|#]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def paragraphs(text: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", text.replace("\r", ""))
    out = []
    for b in blocks:
        lines = [speakable(x) for x in b.split("\n")]
        lines = [x for x in lines if x and not re.fullmatch(r"[-=:\s]+", x)]
        if lines:
            out.append(" ".join(lines))
    return out


def chunks(par: str, size: int = MAX_CHUNK) -> list[str]:
    if len(par) <= size:
        return [par]
    sentences = re.split(r"(?<=[.!?;:])\s+", par)
    out, cur = [], ""
    for s in sentences:
        while len(s) > size:
            cut = s.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if cur and len(cur) + 1 + len(s) > size:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


class ElevenSpeaker:
    def __init__(self, cfg: dict | None = None):
        from providers.tts_elevenlabs import ElevenLabsTTS

        self.tts = ElevenLabsTTS(cfg or {})
        if not self.tts.key:
            raise RuntimeError("no ElevenLabs key; put ELEVENLABS_API_KEY in ~/.vortis/cloud-keys.env")
        from providers import audio

        self.rate = audio.SPEAKER_RATE

    def synth(self, text: str) -> bytes:
        async def go():
            buf = bytearray()
            async for piece in self.tts.speak(text):
                buf += piece
            return bytes(buf)

        return asyncio.run(go())


class Reader:
    def __init__(self, title: str, text: str, speaker=None, play: Callable[[bytes, int, threading.Event], None] | None = None,
                 show: Callable[["Reader"], None] | None = None, on_end: Callable[[str], None] | None = None,
                 guard: Callable[[bool], None] | None = None):
        self.title = title
        self.pars = paragraphs(text)
        if not self.pars:
            raise ValueError("the document has no readable text")
        self.speaker = speaker
        self.play = play or _play
        self.show = show
        self.on_end = on_end
        self.guard = guard or (lambda on: None)
        self.index = 0
        self.jump: int | None = None
        self.stop_flag = threading.Event()
        self.resume_flag = threading.Event()
        self.resume_flag.set()
        self.thread: threading.Thread | None = None
        self.chars_spoken = 0

    @property
    def chars(self) -> int:
        return sum(len(p) for p in self.pars)

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.stop_flag.is_set())

    @property
    def paused(self) -> bool:
        return not self.resume_flag.is_set()

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, daemon=True, name="read-aloud")
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()
        self.resume_flag.set()

    def pause(self) -> None:
        self.resume_flag.clear()

    def resume(self) -> None:
        self.resume_flag.set()

    def skip(self, step: int) -> int:
        self.jump = max(0, min(len(self.pars) - 1, self.index + step))
        return self.jump

    def goto(self, n: int) -> int:
        self.jump = max(0, min(len(self.pars) - 1, n))
        return self.jump

    def _work(self) -> list[tuple[int, int, str]]:
        return [(i, k, c) for i, p in enumerate(self.pars) for k, c in enumerate(chunks(p))]

    def _loop(self) -> None:
        work = self._work()
        audio_q: queue.Queue = queue.Queue(maxsize=2)
        cursor = {"pos": 0, "gen": 0}
        lock = threading.Lock()

        def put(item) -> None:
            while not self.stop_flag.is_set():
                try:
                    audio_q.put(item, timeout=0.3)
                    return
                except queue.Full:
                    continue

        def producer():
            ended = -1
            while not self.stop_flag.is_set():
                with lock:
                    pos, gen = cursor["pos"], cursor["gen"]
                    if pos < len(work):
                        cursor["pos"] = pos + 1
                if pos >= len(work):
                    if ended != gen:
                        ended = gen
                        put((gen, -1, b"", None))
                    self.stop_flag.wait(0.2)
                    continue
                try:
                    pcm, err = self.speaker.synth(work[pos][2]), None
                except Exception as e:
                    pcm, err = b"", e
                put((gen, pos, pcm, err))

        threading.Thread(target=producer, daemon=True, name="read-aloud-synth").start()
        reason = "finished"
        shown = -1
        self.guard(True)
        try:
            while not self.stop_flag.is_set():
                if self.jump is not None:
                    target = next((n for n, w in enumerate(work) if w[0] == self.jump), len(work))
                    with lock:
                        cursor["pos"], cursor["gen"] = target, cursor["gen"] + 1
                    self.jump = None
                    while True:
                        try:
                            audio_q.get_nowait()
                        except queue.Empty:
                            break
                try:
                    item = audio_q.get(timeout=0.5)
                except queue.Empty:
                    continue
                gen, pos, pcm, err = item
                if gen != cursor["gen"]:
                    continue
                if pos < 0:
                    break
                if err:
                    reason = f"error: {err}"
                    break
                self.index = work[pos][0]
                if self.show and self.index != shown:
                    shown = self.index
                    try:
                        self.show(self)
                    except Exception:
                        pass
                self.resume_flag.wait()
                if self.stop_flag.is_set():
                    break
                self.guard(True)
                self.play(pcm, self.speaker.rate, self.stop_flag)
                self.chars_spoken += len(work[pos][2])
            if self.stop_flag.is_set() and reason == "finished":
                reason = "stopped"
        finally:
            self.stop_flag.set()
            self.guard(False)
            if self.on_end:
                self.on_end(reason)

    def render(self) -> str:
        from core.charts import TEXT

        rows = []
        lo = max(0, self.index - 2)
        for i in range(lo, min(len(self.pars), lo + 9)):
            cur = i == self.index
            style = ("border-left:3px solid #59e1ff;background:rgba(89,225,255,.10);color:#fff" if cur
                     else "border-left:3px solid transparent;opacity:.55")
            rows.append(f'<p style="margin:6px 0;padding:6px 12px;{style}">{html.escape(self.pars[i])}</p>')
        state = "PAUSED" if self.paused else "READING"
        head = (f'<div style="display:flex;gap:14px;font-size:12px;opacity:.75;color:{TEXT}">'
                f'<span>{state}</span><span>paragraph {self.index + 1} of {len(self.pars)}</span>'
                f'<span>ElevenLabs</span></div>')
        pct = 100.0 * (self.index + 1) / len(self.pars)
        bar = (f'<div style="height:3px;background:rgba(89,225,255,.15);margin:8px 0">'
               f'<div style="height:3px;width:{pct:.1f}%;background:#59e1ff"></div></div>')
        return head + bar + "".join(rows)


def _play(pcm: bytes, rate: int, stop: threading.Event) -> None:
    import numpy as np
    import sounddevice as sd

    data = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
    if data.size == 0:
        return
    block = rate // 10
    with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
        for i in range(0, data.size, block):
            if stop.is_set():
                return
            out.write(data[i:i + block])


_current: Reader | None = None
_lock = threading.Lock()


def current() -> Reader | None:
    r = _current
    return r if r and r.running else None


def begin(reader: Reader) -> Reader:
    global _current
    with _lock:
        if _current:
            _current.stop()
        _current = reader
    reader.start()
    return reader
