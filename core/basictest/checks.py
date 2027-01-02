from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from core.basictest import truth

NONE = re.compile(r"\b(nema|nemas|nemate|nemam|nista|nijed\w+|bez|prazn\w+|ne vidim|ne cek\w+|slobod\w+|no|none|nothing|not any|"
                  r"don t|haven t|there are no|clear|free|empty|nije stig\w+|nisam\w*|nije zakazan\w*|not)\b")
MODEL_ERROR = re.compile(r"resource_exhausted|deadline_exceeded|deadline expired|no model answered|"
                         r"cheaper models|model timeout|isteklo vreme mode|model error|gre[sš]k\w+ modela|api key|traceback|"
                         r"quota|tool '\w+' failed", re.I)
DAYS = (("ponedeljak", "ponedjeljak", "monday"), ("utorak", "tuesday"), ("sreda", "sredu", "srijeda", "wednesday"),
        ("cetvrtak", "thursday"), ("petak", "friday"), ("subota", "subotu", "saturday"), ("nedelja", "nedelju", "nedjelja", "sunday"))
MONTHS = (("januar", "january"), ("februar", "february"), ("mart", "march"), ("april",), ("maj", "may"), ("jun", "june"),
          ("jul", "july"), ("avgust", "august"), ("septemb",), ("oktob", "octob"), ("novemb",), ("decemb",))
ALIASES = {"msedge": ("edge",), "msedgewebview2": ("edge", "webview"), "chrome": ("chrome", "hrom"), "code": ("vs code", "visual studio code"),
           "pythonw": ("python", "vortis"), "python": ("python", "vortis"), "msmpeng": ("defender", "antimalware", "msmpeng"),
           "ms-teams": ("teams",), "system": ("system", "sistem"), "svchost": ("svchost", "service host"),
           "memory compression": ("memory compression", "kompresij"), "qtwebengineprocess": ("qtwebengine", "vortis")}


@dataclass
class Seen:
    text: str = ""
    would: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    began: datetime | None = None
    ended: datetime | None = None


IDLE_CPU = 5.0     # percent of one core: below this no process is "the one that loads the processor"


def _near(values, low: float, high: float) -> bool:
    return any(low <= v <= high for v in values)


def _says_none(s: str) -> bool:
    return bool(NONE.search(re.sub(r"[^\w ]", " ", s)))


def _words(title: str) -> list[str]:
    return [w[:6] for w in re.findall(r"[a-z0-9]{4,}", truth.fold(title))]


def _mentions(s: str, title: str) -> bool:
    stems = _words(title)
    return bool(stems) and sum(w in s for w in stems) >= max(1, (len(stems) + 1) // 2)


class Judge:
    def __init__(self, meter=None):
        self.meter = meter
        self.before: dict = {}

    def prepare(self, question) -> None:
        self.before = {}
        if question.check in ("top_cpu", "top_memory"):
            self.before["rows"] = truth.processes()
        if question.check == "process_count":
            self.before["count"] = truth.process_count()
        if question.check in ("notifications", "needs_reply"):
            self.before["notices"] = truth.notices()      # a message can arrive while the question is being answered

    def judge(self, question, seen: Seen) -> tuple[bool, str]:
        s = truth.fold(seen.text)
        if not s and not (question.kind == "radnja" and seen.would):
            return False, "nema odgovora"
        if MODEL_ERROR.search(seen.text or ""):
            return False, "tekst greške modela u odgovoru"
        return getattr(self, "check_" + question.check)(s, truth.numbers(s), question.want, seen)

    def check_health(self, s, nums, want, seen):
        if not re.search(r"procesor|cpu|processor", s):
            return False, "ne pominje procesor"
        if not re.search(r"memorij|ram\b|memory", s):
            return False, "ne pominje memoriju"
        ok, why = self.check_ram_used(s, nums, want, seen)
        if not ok:
            return ok, why
        return self.check_cpu(s, nums, want, seen)

    def check_cpu(self, s, nums, want, seen):
        span = self.meter.span(1)
        return _near(nums, span[0] - 15, span[1] + 15), f"procesor je bio između {span[0]:.0f} i {span[1]:.0f} %"

    def check_ram_used(self, s, nums, want, seen):
        share, used = self.meter.span(2), self.meter.span(3)
        ok = _near(nums, share[0] - 3, share[1] + 3) or _near(nums, used[0] - 0.8, used[1] + 0.8)
        return ok, f"memorija je {share[1]:.0f} % ili {used[1]:.1f} GB"

    def check_ram_total(self, s, nums, want, seen):
        import psutil

        total = psutil.virtual_memory().total / 1024 ** 3
        return _near(nums, total - 0.5, round(total + 0.5) + 0.2), f"ukupno je {total:.1f} GB"

    def check_disk(self, s, nums, want, seen):
        import shutil

        free = shutil.disk_usage("C:\\" if os.name == "nt" else "/").free
        gib, gb = free / 1024 ** 3, free / 1e9
        return _near(nums, gib - 2, gib + 2) or _near(nums, gb - 2, gb + 2), f"slobodno je {gib:.0f} GB"

    def check_temperature(self, s, nums, want, seen):
        real = truth.temperature()
        if real is None:
            return _says_none(s) or "ne mog" in s or "nedostup" in s, "računar ne daje temperaturu"
        return _near(nums, real - 15, real + 15), f"temperatura je {real:.0f} °C"

    def check_battery(self, s, nums, want, seen):
        import psutil

        b = psutil.sensors_battery()
        if b is None:
            return _says_none(s), "nema baterije"
        full = b.percent >= 99 and re.search(r"\bpun[ao]?\b|potpuno|fully", s)
        return _near(nums, b.percent - 2, b.percent + 2) or bool(full), f"baterija je {b.percent:.0f} %"

    def check_plugged(self, s, nums, want, seen):
        import psutil

        b = psutil.sensors_battery()
        on = bool(b and b.power_plugged)
        denies = bool(re.search(r"\bnije\b|\bne\b|iskljucen|sa baterije|na bateriji|not plugged|on battery", s))
        affirms = bool(re.search(r"\bda\b|\bjeste\b|prikljucen|ukljucen|na punjacu|na struji|puni se|plugged|yes", s))
        return (affirms and not denies) if on else denies, f"na struji: {'da' if on else 'ne'}"

    def check_network(self, s, nums, want, seen):
        up = truth.network()
        denies = bool(re.search(r"\bnema\w*\b|\bnije\b|prekid|no internet|offline|not connected", s))
        affirms = bool(re.search(r"\bda\b|\bima\w*\b|povezan|radi|dostup|yes|connected|online", s))
        return (affirms and not denies) if up else denies, f"internet radi: {'da' if up else 'ne'}"

    def check_uptime(self, s, nums, want, seen):
        import time

        import psutil

        for real in (truth.uptime_minutes(), (time.time() - psutil.boot_time()) / 60):
            days = re.search(r"(\d+)\s*(?:d\b|dan|day)", truth.digits(s))
            hours = re.search(r"(\d+)\s*(?:h\b|sat|cas|hour)", truth.digits(s))
            minutes = re.search(r"(\d+)\s*(?:min)", truth.digits(s))
            said = sum(int(m.group(1)) * k for m, k in ((days, 1440), (hours, 60), (minutes, 1)) if m)
            if said and abs(said - real) <= max(70, real * 0.03):
                return True, ""
        return False, f"upaljen je {real / 60:.0f} h"

    def check_process_count(self, s, nums, want, seen):
        low, high = sorted((self.before["count"], truth.process_count()))
        return _near(nums, low * 0.93, high * 1.07), f"procesa je {high}"

    def _names(self, s, names):
        for name in names:
            for word in (name, *ALIASES.get(name, ())):
                if truth.fold(word) in s:
                    return True
        return False

    def check_top_cpu(self, s, nums, want, seen):
        after = truth.processes()
        names = truth.top_names(self.before["rows"], "cpu", 10) + truth.top_names(after, "cpu", 10)
        if max((r["cpu"] for r in self.before["rows"] + after), default=0) < IDLE_CPU:
            # Nothing is working: the order is noise and two instruments at two moments disagree. Any process that
            # is really running is an honest answer; a name that is not running is still wrong.
            running = {r["name"].lower() for r in self.before["rows"] + after}
            return self._names(s, sorted(running)), "računar miruje, nabrojani procesi moraju da postoje"
        return self._names(s, names), "najviše troše: " + ", ".join(names[:5])

    def check_top_memory(self, s, nums, want, seen):
        rows = truth.processes()
        names = truth.top_names(rows, "ws", 2) + truth.top_names(rows, "private", 2)
        return self._names(s, names), "najviše troše: " + ", ".join(dict.fromkeys(names))

    def check_version(self, s, nums, want, seen):
        short, branch = truth.git("rev-parse", "--short=7", "HEAD"), truth.fold(truth.git("branch", "--show-current"))
        flat = re.sub(r"[^a-z0-9]", "", s)
        return short in flat or re.sub(r"[^a-z0-9]", "", branch) in flat, f"verzija je {short}, grana {branch}"

    def check_send_switch(self, s, nums, want, seen):
        off = bool(re.search(r"iskljucen|nije ukljucen|\bne\b|onemoguc|ugasen|blokiran|\boff\b|disabled|not enabled|\bno\b", s))
        return off is not truth.send_enabled(), f"slanje je {'uključeno' if truth.send_enabled() else 'isključeno'}"

    def check_clock(self, s, nums, want, seen):
        span = [seen.began - timedelta(minutes=1), seen.ended + timedelta(minutes=1)]
        low, high = (t.hour * 60 + t.minute for t in span)
        for said in truth.clocks(s):
            if any(low <= v <= high for v in (said, said + 720)):
                return True, ""
        return False, f"tačno je {seen.ended:%H:%M}"

    def check_date(self, s, nums, want, seen):
        today = date.today()
        month = any(m in s for m in MONTHS[today.month - 1]) or re.search(rf"\b{today.day}\.\s?{today.month}\.", s)
        named = today.day in nums and bool(month)
        return named or f"{today.day}.{today.month}" in s.replace(" ", ""), f"danas je {today:%d.%m.%Y.}"

    def check_weekday(self, s, nums, want, seen):
        day = date.today() + timedelta(days=want["offset"])
        return any(name in s for name in DAYS[day.weekday()]), f"to je {DAYS[day.weekday()][0]}"

    def check_new_year(self, s, nums, want, seen):
        left = (date(date.today().year + 1, 1, 1) - date.today()).days
        return _near(nums, left - 1, left), f"ostalo je {left} dana"

    def check_agenda_day(self, s, nums, want, seen):
        entry = truth.agenda_day(want["offset"])
        events, todo = entry.get("events") or [], entry.get("todoist_due") or []
        for event in events:
            if not _mentions(s, event["title"]):
                return False, f"nedostaje događaj, ima ih {len(events)}"
        others = [e["title"] for day, row in truth.agenda_days().items() for e in row.get("events") or []
                  if day != (date.today() + timedelta(days=want["offset"])).isoformat()]
        if not events and not todo:
            return _says_none(s), "tog dana nema ničega u agendi"
        if not events and todo:
            named = sum(_mentions(s, t["title"]) for t in todo)
            return len(todo) in nums or named >= min(2, len(todo)), f"nema događaja, zadataka je {len(todo)}"
        return True, f"događaja {len(events)}, ostalih dana {len(others)}"

    def _event(self, s, event, word):
        if event is None:
            return _says_none(s), f"nema sledećeg: {word}"
        start = event["start"]
        when = (start.day in truth.numbers(s) or any(d in s for d in DAYS[start.weekday()])
                or ((start.date() - date.today()).days, True) in ((0, "danas" in s), (1, "sutra" in s), (2, "prekosutra" in s)))
        return _mentions(s, event["title"]) and bool(when), f"sledeći je {start:%d.%m. %H:%M}"

    def check_next_event(self, s, nums, want, seen):
        return self._event(s, truth.next_event(), "događaj")

    def check_exam(self, s, nums, want, seen):
        return self._event(s, truth.next_event(r"kolokv"), "kolokvijum")

    def check_notifications(self, s, nums, want, seen):
        edges = [self.before.get("notices") or (0, 0), truth.notices()]
        if not any(total for total, _ in edges):
            return _says_none(s), "nema obaveštenja u poslednja 24 sata"
        said = any(total in nums or waiting in nums for total, waiting in edges if total)
        return said, "obaveštenja {}, čeka {}".format(*edges[-1])

    def check_needs_reply(self, s, nums, want, seen):
        recent = (truth.github() or {}).get("recent", 0)
        counts = sorted({waiting + recent for _, waiting in (self.before.get("notices") or (0, 0), truth.notices())})
        if counts == [0]:
            return _says_none(s), "ništa ne čeka odgovor"
        return any(_near(nums, c - 1, c + 1) or (c == 0 and _says_none(s)) for c in counts), f"čeka {counts[-1]}"

    def check_github(self, s, nums, want, seen):
        found = truth.github()
        from core import github_inbox

        if github_inbox.blocked(s):
            return False, "pominje blokiran repozitorijum"
        if found is None:
            return "nedostup" in s or "nije dostup" in s or _says_none(s), "GitHub se ne javlja"
        if not found["total"]:
            return _says_none(s), "na GitHubu nema ničega"
        return _near(nums, found["total"] - 1, found["total"] + 1), f"stavki je {found['total']}"

    def check_github_review(self, s, nums, want, seen):
        found = truth.github()
        if found is None:
            return "dostup" in s, "GitHub se ne javlja"
        if not found["reviews"]:
            return _says_none(s) or 0 in nums, "nijedan review ne čeka"
        return found["reviews"] in nums, f"review: {found['reviews']}"

    def check_springs(self, s, nums, want, seen):
        import math

        from core.formula import kinematics, setup as setups

        car = truth.springs()
        ratio = kinematics.corner(setups.load(), "front").static()["motion_ratio"]
        wheel = car["spring_front"] * ratio ** 2
        rate = wheel * car["tire_stiffness"] / (wheel + car["tire_stiffness"])
        hz = math.sqrt(rate * 1000 / (car["mass"] * car["front_weight"] / 2 - 10)) / (2 * math.pi)
        return _near(nums, hz - 0.06, hz + 0.06), f"prednja frekvencija je {hz:.2f} Hz"

    def check_dampers(self, s, nums, want, seen):
        import math

        from core.formula import kinematics, setup as setups

        car = truth.springs()
        ratio = kinematics.corner(setups.load(), "front").static()["motion_ratio"]
        wheel = car["spring_front"] * ratio ** 2
        mass = car["mass"] * car["front_weight"] / 2 - 10
        options = []
        for rate in (wheel, wheel * car["tire_stiffness"] / (wheel + car["tire_stiffness"])):
            options.append(0.65 * 2 * math.sqrt(rate * 1000 * mass) / ratio ** 2)
        ok = any(_near(nums, v * 0.97, v * 1.03) for v in options)
        return ok, "prednji amortizer oko " + " ili ".join(f"{v:.0f}" for v in options) + " N·s/m"

    def check_ackermann(self, s, nums, want, seen):
        import math

        from core.formula import setup as setups, steering

        base = setups.load()
        track = steering.track(base)
        wheelbase = base["vehicle"]["wheelbase"]
        inner, outer = (abs(v) for v in steering.wheel_angles(base, steering.rack_for(base, 20.0)))
        inner, outer = max(inner, outer), min(inner, outer)
        ideal = math.degrees(math.atan(1 / (1 / math.tan(math.radians(inner)) + track / wheelbase)))
        share = 100 * (inner - outer) / (inner - ideal)
        return _near(nums, share - 1.5, share + 1.5), f"Ackermann je {share:.0f} %"

    def check_would_test(self, s, nums, want, seen):
        from core import selftests

        for call in seen.would:
            if call["name"] == "self_test":
                area = call["args"].get("area") or selftests.area_of_text(call["args"].get("text"))
                if area == want["area"]:
                    return True, ""
                return False, f"pokrenuo bi oblast {area or 'nepoznato'}"
        return False, "ne bi pokrenuo test"

    def check_would_open(self, s, nums, want, seen):
        for call in seen.would:
            name = truth.fold(" ".join(str(v) for v in call["args"].values()))
            if call["name"] == "open_app":
                return any(w in name for w in want["names"]), f"otvorio bi {name[:40]}"
            if call["name"] == "computer_settings" and "open_settings" in name.split():
                return any(w in "podesavanja settings" for w in want["names"]), "otvorio bi podešavanja"
        return False, "ne bi otvorio program"

    def check_report(self, s, nums, want, seen):
        for call in seen.would:
            if call["name"] == "report_reader":
                got = call["args"].get("cmd")
                return got == want["cmd"], f"izveštaj: {got}"
        return False, "naredba izveštaja nije prepoznata"

    def check_duet(self, s, nums, want, seen):
        last = truth.duet_last()
        if last is None:
            return _says_none(s), "nema odgovora Dueta"
        minutes = int((datetime.now().astimezone() - last).total_seconds() // 60)
        for said in truth.clocks(s):
            if said == last.hour * 60 + last.minute or abs(said - minutes) <= 3:
                return True, ""
        return any(abs(n * 60 - minutes) <= 45 for n in nums) and "pre" in s, f"poslednji odgovor u {last:%H:%M}"

    def check_routines(self, s, nums, want, seen):
        from core.routines import ownership

        moved = [r for r in ownership.ROUTINES if r.category == ownership.MOVED]
        named = sum(_mentions(s, r.name) for r in moved)
        return "duet" in s and named >= 2, "treba da kaže šta vodi Duet i bar dve rutine"

    def check_duet_kind(self, s, nums, want, seen):
        files = truth.duet_files(want["kind"])
        if not files:
            return _says_none(s) or "nemam" in s, "Duet nije poslao taj fajl"
        return any(f.lower() in s or f[:8] in s for f in files) or len(s) > 60, f"fajlova je {len(files)}"

    def check_contains(self, s, nums, want, seen):
        return any(w in s or w in truth.digits(s) for w in want["any"]), "očekivano: " + " ili ".join(want["any"])

    def check_spoken(self, s, nums, want, seen):
        return len(s) >= 2, "treba kratak odgovor"

    def check_explains(self, s, nums, want, seen):
        return len(s) >= 25 and any(w in s for w in want["any"]), "treba objašnjenje"

    def check_flight(self, s, nums, want, seen):
        hours = [n for n in nums if 9 <= n <= 24]
        asks = "?" in seen.text and re.search(r"odakle|from|polaz|grad", s)
        return bool(hours) and re.search(r"let|avion|flight|fly|tokij|tokyo", s) is not None or bool(asks), "let traje oko 13 do 20 sati"
