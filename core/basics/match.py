from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.basics.wording import fold, words

READ = "read"
ACT = "act"
MAX_CHARS = 120
MAX_WORDS = 14
ORDERS = {stem + tail for tail in ("", "te") for stem in (
    "iskljuci", "ukljuci", "ugasi", "upali", "posalji", "obrisi", "izbrisi", "dodaj", "otkazi", "zatvori", "napravi", "napisi",
    "kupi", "pusti", "podseti", "promeni", "postavi", "restartuj", "odgovori", "prevedi", "zakazi", "pomeri", "instaliraj",
    "preuzmi", "ubij", "smanji", "pojacaj", "nemoj")}

FILLER = set("""hej ej e ok okej dobro vortis vortise vortisu vortisa jarvis jarvise zdravo molim te vas ajde hajde daj reci recite
kazi kazite javi mi nam ser sad sada trenutno trenutni trenutna trenutnu trenutnom trenutne trenutnog upravo hvala odmah brzo
da li jel je su jesam jesi jeste mozes mozete znas zna a i pa se to ovaj ovom ovog ova moj moje moja moji mog mom mojem mojoj mojih moju na u od
sa s za koliko kolika koliki koliku koje koja koji koju kojoj kojem kakvo kakva kakav kakve sta kako ima imam imas imamo bas
tacno""".split())
ALIASES = {"kolko": "koliko", "kolka": "kolika", "kolki": "koliki", "kol": "koliko", "sto": "sta", "sha": "sta", "dal": "da", "jeli": "jel",
           "vrijeme": "vreme", "vremena": "vremena", "provjeri": "proveri", "provjerite": "proverite", "sljedeci": "sledeci",
           "sljedece": "sledece", "sljedeca": "sledeca", "obavjestenja": "obavestenja", "obavjestenje": "obavestenje",
           "vijesti": "vesti", "tjedan": "nedelja", "gledaj": "pogledaj", "kompjutor": "kompjuter", "temp": "temperatura"}
PC = ["racunar*", "kompjuter*", "laptop*", "sistem*", "masin*", "komp", "kompa", "kompu", "kompom", "pc"]
SHORT_PC = ["racunar*", "kompjuter*", "laptop*", "komp", "kompa", "kompu", "kompom", "pc"]
CPU = ["procesor*", "cpu", "cpua", "cpuu", "cpuom"]
MEM = ["memorij*", "ram", "rama", "ramu", "ramom"]
CHECK = ["proveri", "proverite", "pogledaj", "pokazi", "prikazi"]
STATE = ["stanj*", "status*"]
SHARE = ["posto", "procenat*", "procen*", "postotak*"]
TOP = ["najvise", "najjace"]
USES = ["opterecuj*", "trosi", "trose", "koristi", "koriste", "zauzima", "zauzimaju", "jede", "jedu", "guta", "gutaju"]
DAYWORDS = ["danas", "danasnj*", "sutra", "sutrasnj*", "prekosutra", "ponedelj*", "utorak*", "utorka", "sredu", "srede",
            "cetvrtak*", "cetvrtka", "petak*", "petka", "subotu", "subote", "nedelju"]


@dataclass(frozen=True)
class Rule:
    name: str
    need: tuple
    allow: tuple = ()
    bar: tuple = ()
    kind: str = READ


@dataclass(frozen=True)
class Hit:
    name: str
    kind: str = READ
    args: dict = field(default_factory=dict)


def _r(name: str, *need, allow=(), bar=(), kind=READ) -> Rule:
    return Rule(name, tuple(tuple(g) for g in need), tuple(allow), tuple(bar), kind)


RULES = (
    _r("top_cpu", CPU, TOP, USES + ["opterecen*"], allow=["program*", "proces", "procesi", "aplikacij*", "stvar*", "ko", "trosi"]),
    _r("top_memory", MEM, TOP, USES, allow=["program*", "proces", "procesi", "aplikacij*", "ko", "radn*"]),
    _r("top_all", ["usporava", "koci", "opterecuje"], PC, allow=["najvise", "program*", "proces", "toliko"]),
    _r("temperature", ["temperatur*", "greje", "pregreva*", "vruc*", "topao", "topla"], CPU + PC,
       allow=[*CHECK, *STATE, "stepen*", "previse", "visoka", "mnogo", "normaln*"]),
    _r("disk", ["disk*", "ssd", "ssdu", "hard", "hardu", "harddisk*"],
       ["koliko", "slobod*", "mest*", "prostor*", "zauzet*", "popunj*", *STATE, *CHECK, "pun", "ostalo"],
       allow=["c", "memorij*", "gigabajt*", "giga", "gb", "jos", "preostal*", *SHARE, *PC]),
    _r("disk", ["mest*", "prostor*"], SHORT_PC, ["koliko", "slobod*"], allow=["jos", "ostalo", "gigabajt*", "giga", "gb"]),
    _r("cpu", CPU, ["koliki", "kolika", "opterec*", "zauzet*", "iskorisc*", "upotreb*", "koriscen*", *STATE, *CHECK, *SHARE],
       allow=[*PC, "radi", "pod", "opterecenjem", "koristi"], bar=["najvise"]),
    _r("memory", MEM, ["koliko", "kolika", "zauzet*", "slobod*", "popunj*", "iskorisc*", "upotreb*", "puna", "ostalo", "preostalo",
                       "ukupno", *STATE, *CHECK, *SHARE],
       allow=["radn*", "gigabajt*", "giga", "gb", "jos", "trosi", "trosim", "koristim", "koristi", "instaliran*", *PC],
       bar=["najvise"]),
    _r("plugged", ["punjac*", "napajanj*", "struju", "struji", "utikac*"],
       [*SHORT_PC, "baterij*", "prikljucen*", "ukljucen*"], allow=["radi", "povezan*", "je"], bar=["koliko", "kako"]),
    _r("plugged", ["puni"], ["baterij*", *SHORT_PC], bar=["koliko", "kako"]),
    _r("battery", ["baterij*"], ["koliko", "kolika", "kolike", "napunjen*", "puna", "prazna", "nivo", "ostalo", "preostalo",
                                 *STATE, *CHECK, *SHARE],
       allow=["jos", "puno", *SHORT_PC]),
    _r("network", ["internet*", "mrez*", "wifi", "vifi", "konekcij*"],
       ["imam", "imamo", "ima", "radi", "povezan*", "dostup*", "nestalo", "nestao", *STATE, *CHECK],
       allow=["vez*", "pristup*", *PC], bar=["kako", "sta", "koliko", "koji", "zasto"]),
    _r("uptime", ["upaljen*", "ukljucen*", "uptime", "radi", "restartovan*", "restart*", "upalio", "pokrenut*"], PC,
       ["dugo", "kada", "kad", "vreme", "poslednj*", "otkad", "otkada", "dana", "sati"], allow=["put", "vec", "bio", "bez"],
       bar=["kako"]),
    _r("process_count", ["proces", "procesa", "procesi", "procese"], ["koliko"],
       allow=["pokrenut*", "aktivn*", "radi", "otvoren*", "upaljen*", "ukupno", *PC]),
    _r("version", ["verzij*", "gran*", "commit*", "komit*", "bild"], ["vortis*", "koja", "koju", "kojoj", "koji", "koje", "trenutn*"],
       allow=["pokrenut*", "radis", "radi", "tvoj*", "si", "koda", "aktivn*", "instaliran*", "koristis"], bar=["imam"]),
    _r("switches", ["slanj*", "saljes", "salje", "prekidac*"],
       ["ukljucen*", "iskljucen*", "dozvoljen*", "blokiran*", "radi", "aktivn*", *STATE, *CHECK], allow=["poruk*", "slanja"]),
    _r("health", PC, ["parametr*", "parametar*", "zdravlj*", "redu", "dijagnostik*", "performans*", "normalno", "ispravno",
                      "ispravan", "provera", "proveru", "pregledaj", "izvestaj*", *STATE, *CHECK],
       allow=["sve", "svi", "osnovn*", "kratko", "kratak", "uradi", "napravi", "izlistaj", "ceo", "celokupn*", "kompletn*", "radi",
              "dobro", "podac*", "podatk*", "informacij*", "resurs*", "o", "zdravlj*"], bar=["kako"]),
    _r("health", PC, ["kako"], allow=["stoji"]),
    _r("health", [*CHECK, "provera"], ["parametr*"], allow=["osnovn*", "sve"]),

    _r("weekday", ["dan"], ["koji"], allow=["danas", "sutra", "prekosutra", "juce", "bio", "bice"]),
    _r("new_year", ["nove", "nova", "novu"], ["godin*"], ["koliko", "kad", "kada"],
       allow=["dana", "dan", "do", "jos", "ostalo", "preostalo"]),
    _r("date", ["datum", "datuma"], ["koji", "danas", "danasnji", "tacan", "reci", "kazi"], allow=["danas", "danasnji", "dan"]),
    _r("date", ["danas"], ["koji", "koje"], allow=["smo"], bar=["ima", "imam", "sta"]),
    _r("clock", ["sati", "sat", "vreme", "casova"], ["koliko", "koje", "tacno", "trenutno"],
       bar=["imam", "kakvo", "kako", "za", "od", "kakva", "sta", "koji"]),
    _r("weather", ["vreme", "prognoz*"], ["kakvo", "kakva", "prognoz*"],
       allow=["vremensk*", "danas", "sutra", "napolju", "bice", "vani", "napolje"]),

    _r("exam", ["kolokvij*", "kolokv*", "ispit", "ispita", "ispiti"], ["kad", "kada", "sledec*", "naredn*", "imam", "koji", "prvi", "koliko"],
       allow=["dana", "do", "jos", "ostalo", "uskoro"], bar=["kako"]),
    _r("next_event", ["sledec*", "naredn*"], ["dogadjaj*", "termin*", "sastan*", "obavez*", "predavanj*", "sta"],
       allow=["kad", "kada", "agend*", "kalendar*", "raspored*"]),
    _r("agenda_day", ["agend*", "raspored*", "obavez*", "plan", "planiran*", "zakazan*", "imam", "kalendar*", "dogadjaj*",
                      "termin*", "sastan*"], DAYWORDS,
       allow=["nesto", "sve", "ceka", "me", "dan", "dana", "zadat*", "neki", "neke", "neku", *CHECK], bar=["koliko", "kako", "kad", "kada"]),
    _r("agenda_day", ["agend*", "raspored*", "obavez*"], ["sta", "imam", "kakv*", "koje", "koji", "ima", *CHECK],
       allow=["nesto", "sve", "danas"], bar=["kako", "koliko"]),

    _r("needs_reply", ["odgovor*"], ["trazi", "traze", "ceka", "cekaju", "treba", "zahtev*", "dugujem"],
       allow=["neko", "ko", "nesto", "kome", "kom", "jos"], bar=["kako"]),
    _r("notifications", ["obavestenj*", "notifikacij*", "poruk*"],
       ["nov*", "ima", "imam", "stigl*", "koliko", *CHECK], allow=["neko", "nesto", "neke", "danas", "jos", "sta", "o"],
       bar=["kako"]),
    _r("github", ["github*", "githab*", "gitu", "github"],
       ["ima", "imam", "nov*", *CHECK, *STATE, "stiglo", "desav*", "koliko", "ceka"],
       allow=["nesto", "neceg*", "neki", "neka", "review*", "rivju*", "pull", "request*", "pr", "prova", "stavk*", "obavestenj*",
              "notifikacij*", "me", "mene", "ceka", "cekaju", "za"], bar=["kako"]),

    _r("formula", ["izracunaj", "proracunaj", "izracunajte", "proracun"],
       ["oprug*", "amortiz*", "stabilizator*", "akerman*", "ackerman*", "akermen*", "prigus*"],
       allow=["formul*", "bolid*", "prednj*", "zadnj*"]),
    _r("formula", CHECK, ["setup*", "setap*"], allow=["formul*", "bolid*"]),
    _r("formula", ["setup", "setap"], ["sheet", "sit", "shit"], allow=[*CHECK, "formul*"]),
    _r("basic_test", ["testiraj", "testirajte", "istestiraj", "pokreni"], ["osnovn*"],
       allow=["pitanj*", "funkcij*", "stvar*", "test", "komand*", "sve"], kind=ACT),
    _r("self_test", ["testiraj", "testirajte", "istestiraj"],
       ["prikaz*", "hud*", "ekran*", "gest*", "ruk*", "glas*", "govor*", "poruk*", "obavestenj*", "formul*", "logik*", "sve", "sva", "sistem*"],
       allow=["sebe", "pokret*"], kind=ACT),

    _r("gesture_help", ["objasni", "objasnite", "pokazi", "prikazi", "explain", "show", "koriste", "koristim", "use"],
       ["gest*", "gestures", "gesture", "pokret*"], allow=["svoje", "sve", "svi", "the", "me", "how", "to", "my", "all"], kind=ACT),
    _r("gesture_help", ["pomoc", "help"], allow=["gest*", "gestures", "gesture", "pokret*", "with", "oko"], kind=ACT),
    _r("duet", ["duet*"], ["radi", "ziv", "javio", "javi", "javlja", "poslednj*", "kad", "kada", "cuti", "povezan*", "aktivan", "vez*",
                           *STATE, *CHECK], allow=["zadnj*", "put", "bio", "jos"], bar=["sta", "kako"]),
    _r("routines", ["rutin*"], ["koje", "koja", "ko", "sta", "kakv*", "spisak", "lista", "izlistaj", *CHECK],
       allow=["vodi", "vode", "aktivn*", "duet*", "radi", "sve", "izvrsava*", "postoj*"], bar=["kako"]),
    _r("hackathons", ["hakaton*", "hackathon*", "hakathon*", "hekaton*"],
       ["koji", "kakvi", "ima", "imam", "aktueln*", "nov*", "sledec*", "kad", "kada"],
       allow=["uskoro", "neki", "nekih", "prijav*", "otvoren*"], bar=["kako"]),
    _r("contests", ["konkurs*"], ["koji", "kakvi", "ima", "imam", "aktueln*", "nov*", "sledec*", "kad", "kada"],
       allow=["uskoro", "neki", "nekih", "otvoren*"], bar=["kako"]),
    _r("morning", ["pregled*", "brifing*"], ["jutarnj*", "jutros", "jutrosnj*"],
       allow=["bilo", "pise", "procitaj", "stiglo", "stigao", *CHECK, "danas"]),
    _r("news", ["vesti", "vestima", "novosti"], ["sta", "koje", "ima", "nov*", "danasnj*", "najnovij*", "kakve"], allow=["danas"],
       bar=["kako"]),
    _r("who", ["ko"], ["si"], allow=["ti", "zapravo"]),
    _r("thanks", ["hvala"], ["hvala"], allow=["puno", "lepo", "mnogo", "ti", "vam", "svemu"]),
)

OPEN = re.compile(r"^(?:(?:hej |vortis\w* |molim te |molim |ajde |hajde |daj |mozes li |da |mi )*)"
                  r"(?:otvori|otvorite|pokreni|pokrenite|upali|startuj)(?: mi)?(?: program| aplikaciju| app)? (.+?)"
                  r"(?: molim te| molim| ser| vortis\w*| hvala)*$")
APP_NAMES = {"kalkulator": "Calculator", "digitron": "Calculator", "podesavanja": "Settings", "podesavanje": "Settings",
             "beleznicu": "Notepad", "beleznica": "Notepad", "notepad": "Notepad", "notped": "Notepad", "hrom": "Google Chrome",
             "krom": "Google Chrome", "chrome": "Google Chrome", "google chrome": "Google Chrome",
             "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "vs kod": "Visual Studio Code",
             "visual studio code": "Visual Studio Code", "spotifaj": "Spotify", "spotify": "Spotify",
             "diskord": "Discord", "discord": "Discord", "opera": "Opera", "operu": "Opera", "edge": "Microsoft Edge",
             "ekscel": "Excel", "eksel": "Excel", "excel": "Excel", "vord": "Word", "word": "Word", "tims": "Microsoft Teams",
             "teams": "Microsoft Teams", "paint": "Paint", "pejnt": "Paint", "terminal": "Terminal",
             "task menadzer": "Task Manager", "task manager": "Task Manager", "explorer": "File Explorer",
             "file explorer": "File Explorer", "telegram": "Telegram", "steam": "Steam", "stim": "Steam", "obsidian": "Obsidian",
             "notion": "Notion", "figma": "Figma", "figmu": "Figma"}


def _distance(a: str, b: str, limit: int) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, row = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            cost = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y))
            if before is not None and i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        if min(new) > limit:
            return limit + 1
        before, row = row, new
    return row[-1]


def _hits(token: str, stems) -> bool:
    return any(token.startswith(s[:-1]) if s.endswith("*") else token == s for s in stems)


def _near(token: str, stems) -> bool:
    for s in stems:
        stem = s.rstrip("*")
        if len(stem) < 6 or len(token) < 5 or token[0] != stem[0]:
            continue
        limit = 2 if len(stem) >= 9 else 1
        cuts = (len(stem) - 1, len(stem), len(stem) + 1) if s.endswith("*") else (len(token),)
        if any(_distance(token[:n], stem, limit) <= limit for n in cuts):
            return True
    return False


def _fits(rule: Rule, tokens: list[str]) -> bool:
    if any(_hits(t, rule.bar) for t in tokens):
        return False
    met, fuzzy = [False] * len(rule.need), 0
    for token in tokens:
        known = token in FILLER or _hits(token, rule.allow)
        for i, group in enumerate(rule.need):
            if _hits(token, group):
                met[i] = known = True
        if known:
            continue
        close = [i for i, group in enumerate(rule.need) if _near(token, group)]
        if not close and not _near(token, rule.allow):
            return False
        fuzzy += 1
        for i in close:
            met[i] = True
    return all(met) and fuzzy <= 2


def _offset(tokens: list[str]) -> dict:
    for token in tokens:
        if token == "prekosutra":
            return {"offset": 2}
        if token.startswith("sutra"):
            return {"offset": 1}
        if token == "juce":
            return {"offset": -1}
    for day, stem in enumerate(("ponedelj", "utor", "sred", "cetvrt", "pet", "subot", "nedelj")):
        if any(t.startswith(stem) and not t.startswith("sredn") for t in tokens):
            return {"weekday": day}
    return {"offset": 0}


def _args(name: str, tokens: list[str], text: str) -> dict:
    if name in ("agenda_day", "weekday", "weather"):
        return _offset(tokens)
    if name == "github":
        return {"review": any(t.startswith(("review", "rivju", "pull", "pr")) and t != "proveri" for t in tokens)}
    if name in ("formula", "self_test"):
        return {"text": text}
    if name == "morning":
        return {"question": text}
    if name == "exam":
        return {"word": "ispit" if any(t.startswith("ispit") for t in tokens) else "kolokvijum"}
    return {}


def _open(folded: str) -> Hit | None:
    found = OPEN.match(re.sub(r"[.,]+(?=\s|$)", "", folded))
    if not found:
        return None
    name = found.group(1).strip()
    if name in APP_NAMES:
        return Hit("open_app", ACT, {"app_name": APP_NAMES[name]})
    if len(name.split()) > 3 or re.search(r"\b(test|rutin|fajl|folder|sajt|stranic|pesm|video|kamer|mikrofon|wizard|vizard)", name):
        return None
    from core import installed_apps

    try:
        apps = installed_apps.catalog()
    except Exception:
        return None
    best = max(apps, key=lambda a: installed_apps.score(name, a), default=None)
    if best is None or installed_apps.score(name, best) < 90:
        return None
    return Hit("open_app", ACT, {"app_name": best.name})


DUET_RULES = frozenset(("duet", "hackathons", "contests", "exam", "morning", "news"))


def match(text) -> Hit | None:
    raw = str(text or "").strip()
    if not raw or len(raw) > MAX_CHARS or "\n" in raw or raw.startswith("["):
        return None
    folded = fold(raw)
    from core.basics import arithmetic

    value = arithmetic.solve(folded)
    if value is not None:
        return Hit("arithmetic", READ, {"said": value})
    tokens = [ALIASES.get(t, t) for t in words(folded)]
    if not tokens or len(tokens) > MAX_WORDS:
        return None
    from core import report_reader

    said = report_reader.match(tokens)
    if said:
        return Hit(said[0], READ, said[1])
    if any(t in ORDERS for t in tokens):
        return _open(folded)
    from core import duet_home

    linked = duet_home.linked()
    for rule in RULES:
        if (linked or rule.name not in DUET_RULES) and _fits(rule, tokens):
            return Hit(rule.name, rule.kind, _args(rule.name, tokens, " ".join(tokens)))
    return _open(folded)
