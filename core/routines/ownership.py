from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from core import duet_home
from core.files import atomic_write

DUET = "duet"
VORTIS = "vortis"

MOVED = "moved"
LOCAL = "local"
TECHNICAL = "technical"
USER = "user"

CATEGORY_TITLES = {
    MOVED: "Rutine koje vodi Duet",
    LOCAL: "Rutine koje vodi Vortis",
    TECHNICAL: "Tehnički poslovi, nisu obaveštenja",
    USER: "Ono što korisnik sam zada",
}

OWNERS_PATH = Path.home() / ".vortis" / "routine_owners.json"


@dataclass(frozen=True)
class Routine:
    key: str
    name: str
    category: str
    owner: str
    schedule: str
    description: str
    builtins: tuple = ()
    sources: str = ""


ROUTINES = (
    Routine("morning_brief", "Jutarnji pregled", MOVED, DUET,
            "svaki dan u 08:00 i pri pokretanju Vortisa",
            "Pregled dana: agenda, Todoist, pošta koja čeka odgovor, stanje integracija.",
            ("morning_brief",), "Google Calendar, Todoist, Gmail (samo čitanje), GitHub"),
    Routine("opening_briefing", "Uvodni brifing", MOVED, DUET,
            "pri pokretanju Vortisa, jednom po pokretanju",
            "Pozdrav i kratke vesti na temu koju korisnik prati.",
            ("briefing",), "vesti po temama koje korisnik prati"),
    Routine("news_watch", "Praćenje vesti", MOVED, DUET,
            "na 30 minuta",
            "Javlja nove naslove na temama koje korisnik prati.",
            ("news_watch",), "pretraga vesti po temama iz ~/.vortis memorije"),
    Routine("checkin", "Proaktivni razgovor", MOVED, DUET,
            "posle 15 minuta tišine, najviše na 20 minuta",
            "Neupitan pozdrav ili savet o projektima i raspoloženju.",
            ("checkin",)),
    Routine("hackathon_radar", "Radar hakatona", MOVED, DUET,
            "svaki dan u 07:00",
            "Novi hakatoni koji odgovaraju profilu korisnika. Kod u Vortisu je uklonjen, Duet radi dnevni pregled hakatona.",
            ("hackathon_radar",), "Devpost, Devfolio"),
    Routine("todoist_overdue", "Todoist zadaci koji kasne", MOVED, DUET,
            "dvaput dnevno, jutro 08-12h i popodne 14-18h",
            "Podseća koliko Todoist zadataka čeka danas i koliko kasni.",
            (), "Todoist"),
    Routine("event_reminders", "Podsetnici za događaje", LOCAL, VORTIS,
            "60 i 15 minuta pre svakog događaja iz agende",
            "Glasovni podsetnik pre događaja koji je u agendi na računaru."),
    Routine("evening_report", "Večernji izveštaj", LOCAL, VORTIS,
            "svaki dan u 21:00",
            "Šta je danas urađeno i šta čeka sutra, iz podataka na računaru, bez AI modela.",
            ("evening_report",), "agenda, režimi, git, kartice, pozadinski zadaci, obaveštenja"),
    Routine("test_rotation", "Dnevni testovi", LOCAL, VORTIS,
            "svaki dan u 13:20",
            "Windows Task Scheduler zadatak Vortis dnevni testovi pokreće rotaciju samotestova po oblastima (scripts/daily_tests.py), rezultat u dnevnom logu."),
    Routine("duet_poll", "Prijem iz Duet foldera", TECHNICAL, VORTIS,
            "na 60 sekundi",
            "Čita duet-output, obrađuje fajlove i prebacuje ih u done. Potrebno da stignu odgovori i odobrene akcije."),
    Routine("duet_scan", "Sken za Duet", TECHNICAL, VORTIS,
            "svaki dan u 20:30",
            "Šalje Duetu stanje repoa, testova i GitHub stavki da bi mogao da predlaže.",
            ("duet_scan",)),
    Routine("duet_selftest", "Provera veze sa Duetom", TECHNICAL, VORTIS,
            "svaki dan u 08:45",
            "Ping i provera da li Duet odgovara; ne obaveštava korisnika.",
            ("duet_selftest",)),
    Routine("saved_videos", "Sačuvani videi", TECHNICAL, VORTIS,
            "nedeljom u 10:00",
            "Čita novi Instagram izvoz sa ovog računara; teme i YouTube predloge pravi samo ako je korisnik to uključio.",
            ("saved_videos",)),
    Routine("notification_mirror", "Windows obaveštenja o porukama", TECHNICAL, VORTIS,
            "na 30 sekundi",
            "Prati obaveštenja poruka na računaru i javlja novu direktnu poruku."),
    Routine("social_slots", "Termini za društvene mreže", TECHNICAL, VORTIS,
            "12:30 i 19:30, samo ako ima nacrta u redu",
            "Prikazuje nacrte koje je Duet poslao i koje korisnik odobrava."),
    Routine("away_mode", "Odsustvo", TECHNICAL, VORTIS,
            "na 3 sekunde proverava zaključavanje Windows-a",
            "Pri zaključavanju sakuplja, pri otključavanju izgovara šta se desilo."),
    Routine("optimizer", "Stanje računara", TECHNICAL, VORTIS,
            "na 30 sekundi uzorak, javlja najviše na 45 minuta",
            "Upozorava kad računar zastaje (RAM, CPU, procesi). Duet ne vidi računar."),
    Routine("phone_link", "Veza sa telefonom", TECHNICAL, VORTIS,
            "stalno",
            "Prima poruke sa telefona za Vortis; nije obaveštenje."),
    Routine("user_reminders", "Podsetnici koje korisnik sam zada", USER, VORTIS,
            "kad ih korisnik postavi",
            "Jednokratni podsetnik, JARVISReminder zadatak u Task Scheduler-u, glasovna rutina i "
            "pregled za dan koji korisnik izričito zatraži. Radi tačno u zadato vreme."),
    Routine("stock_watch", "Berzanski nivoi koje korisnik sam zada", USER, VORTIS,
            "dok ga korisnik ne ugasi",
            "Tabla sa cenama i nivoima koje je korisnik postavio glasom; javlja kad cena pređe nivo."),
    Routine("pomodoro", "Pomodoro tajmer", USER, VORTIS,
            "dok traje",
            "Odbrojavanje koje korisnik pokrene."),
)

DUET_ONLY = frozenset(("hackathon_radar", "duet_poll", "duet_scan", "duet_selftest"))

_BY_KEY = {r.key: r for r in ROUTINES}
_BY_BUILTIN = {name: r for r in ROUTINES for name in r.builtins}


def _overrides() -> dict:
    try:
        data = json.loads(OWNERS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get(key: str) -> Routine | None:
    return _BY_KEY.get(key)


def owner(key: str) -> str:
    routine = _BY_KEY.get(key)
    if routine is None:
        return VORTIS
    if routine.category != MOVED:
        return routine.owner
    chosen = _overrides().get(key)
    if chosen in (DUET, VORTIS):
        return chosen
    return routine.owner if duet_home.linked() else VORTIS


def vortis_runs(key: str) -> bool:
    return owner(key) == VORTIS


def key_for_builtin(name: str) -> str | None:
    routine = _BY_BUILTIN.get(str(name or ""))
    return routine.key if routine else None


def builtin_runs_here(name: str) -> bool:
    key = key_for_builtin(name)
    return True if key is None else vortis_runs(key)


def entries() -> list[dict]:
    linked = duet_home.linked()
    return [{"key": r.key, "name": r.name, "category": r.category, "owner": owner(r.key),
             "schedule": r.schedule, "description": r.description, "sources": r.sources}
            for r in ROUTINES if linked or r.key not in DUET_ONLY]


def owned_by(who: str) -> list[dict]:
    return [e for e in entries() if e["owner"] == who]


def set_owner(key: str, who: str) -> None:
    routine = _BY_KEY.get(key)
    if routine is None or routine.category != MOVED:
        raise ValueError("only the moved routines can change owner")
    if who not in (DUET, VORTIS):
        raise ValueError("owner is duet or vortis")
    data = _overrides()
    data[key] = who
    OWNERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(OWNERS_PATH, json.dumps(data, ensure_ascii=False, indent=1))


def table_text() -> str:
    lines = []
    for category in (MOVED, LOCAL, TECHNICAL, USER):
        rows = [e for e in entries() if e["category"] == category]
        if not rows:
            continue
        lines.append(CATEGORY_TITLES[category] + ":")
        for e in rows:
            who = "Duet" if e["owner"] == DUET else "Vortis"
            lines.append(f"- {e['name']} ({who}): {e['schedule']}. {e['description']}")
    return "\n".join(lines)
