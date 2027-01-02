from __future__ import annotations

import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from core.basics import answers, local, plain
from core.basics.match import ACT, READ, Hit, match
from core.basics.wording import words

LOCAL = "lokalno"
LOCAL_MODEL = "lokalni model"
SIDE_MODEL = "rezervni model"
SORRY = "objašnjenje"
LIVE_WAIT_S = 12.0
VOICE_WAIT_S = 10.0
SIDE_WAIT_S = 8.0
LOCAL_EXTRA_S = 5.0
ANSWER_WAIT_S = 8.0
SPOKEN_LIMIT = 420
HAND_S = 25.0
STALE_S = 30.0
EXACT = "Izgovori tačno ovu rečenicu, na jeziku na kom je napisana, reč po reč, bez ijedne reči više i bez pozivanja alata: "
GIVEN = "Odgovor je već izračunat i prikazan korisniku, ništa više ne proveravaj. " + EXACT
READ_ONLY = "Nijedan alat nije potreban. Izgovori samo rečenicu koju si upravo dobio."
AGAIN = "[Veza je prekinuta usred odgovora i korisnik ga nije dobio. Odgovori sada na ovo:]\n"
LATE = "Korisnik je već dobio odgovor na ovo. Ne radi ništa i ne govori ništa."
SIDE_SYSTEM = ("Ti si Vortis, lični asistent. Odgovaraš na jeziku korisnikove poruke (srpski je ekavica, latinica), najviše tri kratke rečenice, korisnika oslovljavaš sa ser. "
               "Nemaš pristup računaru, kalendaru, porukama ni internetu i ne smeš da tvrdiš da si nešto uradio. "
               "Ako je tražena radnja ili podatak koji nemaš, odgovori samo: DALJE")
ADDRESSED = re.compile(r"^(?:koliko|koji|koja|koje|kako|kad|kada|gde|ko|sta|zasto|da|li|ima|imam|jel|je|proveri|pokazi|otvori|pokreni|reci|kazi|"
                       r"napravi|napisi|nadji|objasni|testiraj|izracunaj|zatvori|ugasi|upali|pusti|posalji|podseti|dodaj|obrisi|prevedi|procitaj)$")


def apology(text: str, error="") -> str:
    from core import session_rules

    tokens = words(text)
    if session_rules.is_serbian() or match(text) is not None or any(ADDRESSED.match(t) for t in tokens):
        return plain.sorry(error)
    return "I cannot answer that right now, sir. Please try again in a few minutes."


def shorten(text: str, limit: int = SPOKEN_LIMIT) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    kept = ""
    for part in re.split(r"(?<=[.!?;])\s+", text):
        if kept and len(kept) + len(part) > limit:
            break
        kept = f"{kept} {part}".strip()
    return kept[:limit + 200].rstrip(" ;,") + ". Ostalo je na ekranu, ser." if kept else text[:limit]


def expects_answer(text: str) -> bool:
    tokens = words(text)
    while tokens and tokens[0].startswith(("vortis", "jarvis", "hej")):
        tokens = tokens[1:]
    return len(tokens) >= 2 and ("?" in str(text) or match(text) is not None or bool(ADDRESSED.match(tokens[0])))


def opened(name: str, result: str) -> str:
    low = str(result).lower()
    if "status=done" in low:
        if "in_front=true" in low:
            return f"Otvoreno je: {name}, u prvom planu, ser."
        if "minimized=true" in low:
            return f"Otvoreno je: {name}, ali je prozor spušten na traku, ser."
        if "in_front=false" in low:
            other = re.search(r'in_front_now=(?:"([^"]+)"|(\S+))', str(result))
            ahead = f" U prvom planu je {other.group(1) or other.group(2)}." if other else ""
            return f"Otvoreno je: {name}, ali nije u prvom planu, ser.{ahead}"
        return f"Otvoreno je: {name}, ser."
    if "status=failed" in low or "failed" in low[:40]:
        return f"Nisam uspeo da otvorim {name}, ser."
    if "status=ask" in low:
        return f"Nisam siguran koji program je {name}, ser. Recite mi tačan naziv."
    if "window_open=false" in low:
        return f"Pokrenuo sam {name}, ser, ali se prozor nije pojavio."
    return f"Pokrenuo sam {name}, ser, ali još nisam potvrdio da se prozor pojavio."


def acted(hit: Hit, result: str) -> str:
    if hit.name == "open_app":
        from core import dryrun

        return f"Proba: otvorio bih {hit.args['app_name']}." if result == dryrun.NOTE else opened(hit.args["app_name"], result)
    return str(result)


@dataclass
class Waiting:
    text: str
    at: float
    limit: float
    resent: bool = False


class Basics:
    def __init__(self, show, say, live, act, clock=time.monotonic):
        self._show, self._say, self._live, self._act = show, say, live, act
        self._clock = clock
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(3, thread_name_prefix="basics")
        self._waiting: Waiting | None = None
        self._tools = 0
        self.stale, self._stale_at = False, 0.0
        self.recent: list[tuple[str, str]] = []

    def submit(self, text: str):
        self.stale = False
        self.clear()
        return self._pool.submit(self._guard, text)

    def _guard(self, text: str) -> None:
        try:
            self.handle(text)
        except Exception as e:
            traceback.print_exc()
            self.reply(text, apology(text, e), SORRY)

    def handle(self, text: str) -> None:
        hit = match(text)
        if hit is not None:
            said = self.resolve(hit)
            if said:
                self.reply(text, said, LOCAL)
                return
        elif local.FIRST and local.suits(text):
            if not local.loaded():
                local.warm()          # this one goes online; the next simple question finds the model ready
            else:
                said = local.ask(text)
                if said:
                    self.reply(text, local.FIRST_NOTE + said, LOCAL_MODEL)
                    return
        self.forward(text)

    def resolve(self, hit: Hit) -> str:
        try:
            if hit.kind == ACT:
                return acted(hit, self._act(*answers.tool_call(hit)))
            return answers.answer(hit) or ""
        except Exception as e:
            print(f"[Basics] {hit.name}: {type(e).__name__}: {e}")
            return ""

    def compute(self, hit: Hit):
        return self._pool.submit(self.resolve, hit)

    def reply(self, question: str, text: str, source: str) -> None:
        self.clear()
        self.recent = [*self.recent, (question, text)][-3:]
        print(f"[Basics] {source}: {len(text)} znakova")
        self._show(question, text, source)
        self._say(shorten(text))

    def context(self) -> str:
        rows, self.recent = self.recent, []
        return "" if not rows else ("[Već odgovoreno korisniku, samo kontekst: "
                                    + " | ".join(f"{q} -> {a[:300]}" for q, a in rows) + "]\n")

    def act_late(self, hit: Hit, speak: bool) -> None:
        def work():
            said = self.resolve(hit)
            if said:
                self._show("", said, LOCAL)
                if speak:
                    self._say(shorten(said))

        self._pool.submit(work)

    def forward(self, text: str) -> None:
        self.expect(text, LIVE_WAIT_S)
        if not self._live(self.context() + text):
            self.clear()
            self.fallback(text, "no live session")

    def expect(self, text: str, limit: float = VOICE_WAIT_S) -> None:
        with self._lock:
            self._waiting = Waiting(text, self._clock(), limit)

    def clear(self) -> None:
        with self._lock:
            self._waiting = None

    def answered(self) -> None:
        self.clear()

    def hearing(self) -> None:
        with self._lock:
            if self._waiting:
                self._waiting.at = self._clock()

    def reconnected(self) -> None:
        with self._lock:
            w = self._waiting
            if w is None or w.resent:
                return
            w.resent, w.at, self._tools = True, self._clock(), 0
        print("[Basics] the session was replaced during an answer, asking again")
        self._pool.submit(self._live, AGAIN + w.text)

    def tool(self, step: int) -> None:
        with self._lock:
            self._tools = max(0, self._tools + step)
            if self._waiting:
                self._waiting.at = self._clock()

    def overdue(self) -> str:
        with self._lock:
            w = self._waiting
            if w is None or self._tools or self._clock() - w.at < w.limit:
                return ""
            self._waiting = None
            return w.text

    def tick(self) -> None:
        if self.stale and self._clock() - self._stale_at > STALE_S:
            self.stale = False
        text = self.overdue()
        if text:
            self.stale, self._stale_at = True, self._clock()
            self._pool.submit(self._rescue, text)

    def empty_turn(self, text: str) -> None:
        if expects_answer(text):
            self._pool.submit(self._rescue, text)

    def _rescue(self, text: str) -> None:
        try:
            hit = match(text)
            said = self.resolve(hit) if hit is not None else ""
            if said:
                self.reply(text, said, LOCAL)
            else:
                self.fallback(text, "model timeout")
        except Exception as e:
            traceback.print_exc()
            self.reply(text, apology(text, e), SORRY)

    def fallback(self, text: str, error: str) -> None:
        said, problem = side_answer(text)
        if said:
            self.reply(text, said, SIDE_MODEL)
        else:
            self.reply(text, apology(text, problem or error), SORRY)


def side_answer(text: str, limit: float = SIDE_WAIT_S) -> tuple[str, str]:
    box: list = []
    end = time.monotonic() + limit + LOCAL_EXTRA_S

    def work():
        from core import models

        try:
            said = models.Cascade(label="basics").text(SIDE_SYSTEM, text, budget=limit, cheap_only=True, skip=("ollama",))
            box.append((local.usable(said), ""))
        except Exception as e:
            print(f"[Basics] side model: {str(e)[:300]}")
            box.append(("", str(e)))

    thread = threading.Thread(target=work, name="basics-side", daemon=True)
    thread.start()
    spare: list[str] = []
    second = None
    if local.suits(text):
        second = threading.Thread(target=lambda: spare.append(local.ask(text, limit + LOCAL_EXTRA_S)), name="basics-local",
                                  daemon=True)
        second.start()
    thread.join(limit)
    said, problem = box[0] if box else ("", "timeout")
    if not said and second is not None:
        second.join(max(0.0, end - time.monotonic()))     # a side model that fails at once leaves its time to the local one
        if spare and spare[0]:
            return local.UNSURE + spare[0], ""
    return said, problem


@dataclass
class Turn:
    raw: str = ""
    hit: Hit | None = None
    answer: object = None
    shown: bool = False
    handed: bool = False
    tools: int = 0
    sound: bool = False
    handed_at: float = 0.0
    spoke: bool = False


AT_THE_END = ("report_yes", "report_later")


class VoiceTurn:
    def __init__(self, basics: Basics):
        self.basics = basics
        self.reset()

    def reset(self) -> None:
        self.turn = Turn()
        self.held: list[bytes] = []
        self.words: list[str] = []

    def hand(self) -> None:
        self.turn.handed, self.turn.handed_at, self.turn.spoke = True, self.basics._clock(), False
        self.held, self.words = [], []

    def spoken_for(self) -> None:
        self.reset()
        self.turn.shown = True
        self.hand()

    def _expire(self) -> None:
        if self.turn.handed and not self.turn.spoke and self.basics._clock() - self.turn.handed_at > HAND_S:
            self.reset()

    @property
    def claimed(self) -> bool:
        return self.turn.hit is not None

    @property
    def holding(self) -> bool:
        return self.claimed and not self.turn.handed

    def heard(self, raw: str) -> None:
        if self.turn.handed:
            self.reset()
        self.basics.stale = False
        self.turn.raw += raw
        self.basics.expect(self.text(), VOICE_WAIT_S) if expects_answer(self.text()) else self.basics.clear()
        if self.turn.sound or self.turn.tools:
            self.claim()

    def text(self) -> str:
        return " ".join(self.turn.raw.split())

    def claim(self) -> bool:
        if self.turn.handed:
            return True
        hit = match(self.text())
        if hit is None or hit.kind != READ:
            self.turn.hit = None
            return False
        if self.turn.hit != hit:
            self.turn.hit = hit
            self.turn.answer = None if hit.name in AT_THE_END else self.basics.compute(hit)
        return True

    def result(self) -> str:
        if self.turn.answer is None and self.turn.hit is not None:
            self.turn.answer = self.basics.compute(self.turn.hit)
        if self.turn.answer is None:
            return ""
        try:
            return self.turn.answer.result(timeout=ANSWER_WAIT_S) or ""
        except Exception:
            return ""

    def sound(self, data: bytes) -> bool:
        self._expire()
        self.turn.sound = True
        self.basics.hearing()
        if self.turn.handed:
            self.turn.spoke = True
        if self.turn.handed or not self.claim():
            return True
        self.held.append(data)
        return False

    def said(self, text: str) -> bool:
        self._expire()
        if self.turn.handed:
            return False
        if not self.claim():
            return True
        self.words.append(text)
        return False

    def tool_reply(self) -> str | None:
        self.turn.tools += 1
        if self.turn.handed and self.turn.answer is None:
            return READ_ONLY
        if not self.claim():
            return None
        text = self.result()
        if not text:
            self.turn.hit = None
            return None
        self._show(text)
        self.hand()
        return f"{GIVEN}„{shorten(text)}“"

    def _show(self, text: str) -> None:
        if not self.turn.shown:
            self.turn.shown = True
            self.basics._show("", text, LOCAL)

    def complete(self) -> tuple[str, list[bytes], list[str]]:
        turn, held, words_ = self.turn, self.held, self.words
        if turn.handed:
            if turn.spoke:
                self.reset()
            return "", [], []
        if self.claim():
            text = self.result()
            if text:
                self._show(text)
                self.hand()
                return shorten(text), [], []
        hit = None if turn.tools else match(self.text())
        self.reset()
        if hit is not None and hit.kind == ACT:
            self.basics.act_late(hit, not turn.sound)
        return "", held, words_
