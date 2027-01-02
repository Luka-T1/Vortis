from __future__ import annotations

import re
import unicodedata

UNITS = {"nula": 0, "jedan": 1, "jednu": 1, "dva": 2, "dve": 2, "tri": 3, "cetiri": 4, "pet": 5, "sest": 6, "sedam": 7,
         "osam": 8, "devet": 9, "deset": 10, "jedanaest": 11, "dvanaest": 12, "petnaest": 15, "dvadeset": 20,
         "trideset": 30, "cetrdeset": 40, "pedeset": 50, "sezdeset": 60, "sedamdeset": 70, "osamdeset": 80,
         "devedeset": 90, "sto": 100, "dvesta": 200, "trista": 300}
EVENTS = (("acceleration", r"ubrzanj|akceleracij|acceleration"), ("skidpad", r"skid ?pad|osmic"),
          ("autocross", r"auto ?(kros|cross)|krug"), ("endurance", r"endurans|endurance|izdrzljiv"))
PARAMS = (("ackermann", r"a[ck]+erman"), ("caster", r"k?[ck]aster"), ("camber", r"[ck]amber|nagib tock"),
          ("toe", r"\btoe\b|\btrap"), ("scrub", r"s[ck]rab|scrub"), ("kingpin", r"king ?pin"),
          ("bump_steer", r"bump ?ste|bamp ?sti"), ("arb_front", r"prednj\w* stabiliz"), ("arb_rear", r"zadnj\w* stabiliz"),
          ("spring_front", r"prednj\w* oprug"), ("spring_rear", r"zadnj\w* oprug"), ("roll_center", r"cent\w+ valjanj|roll cent"),
          ("cg_height", r"tezist"), ("mass", r"\bmas[aeu]\b"), ("front_weight", r"raspodel\w+ tez"),
          ("power_kw", r"\bsnag"), ("rack_per_rev", r"hod letv|odnos upravlj"))
SCENES = (("balance", r"podupravlj|preupravlj|balans|understeer|oversteer"), ("bump_steer", r"bump ?ste|bamp ?sti"),
          ("scrub", r"s[ck]rab|scrub"), ("heavy_steering", r"tezak volan|sil\w+ na volan|volan\w* tez"),
          ("roll_center", r"cent\w+ valjanj|roll cent"), ("kickback", r"kick ?back|kikbek|trzanj|trza "),
          ("camber", r"[ck]amber"), ("load_transfer", r"prenos|stabilizator"), ("ackermann", r"a[ck]+erman"))
TOPICS = (("opruge", r"oprug|frekvencij"), ("amortizeri", r"amortiz|prigus"), ("stabilizator", r"stabiliz|krutost\w* valjanj"),
          ("prenos", r"prenos"), ("ackermann", r"a[ck]+erman"), ("letva", r"letv|odnos upravlj"),
          ("volan", r"sil\w* na volan|sil\w* ruk|volan"), ("geometrija", r"geometri"), ("podesavanje", r"podesavanj|[ck]amber|caster|\btrap"),
          ("skidpad", r"skid ?pad|osmic"), ("sheet", r"setup sheet|setap sheet|\bsheet\b"))
VIEWS = (("step", r"step ste|odziv"), ("slalom", r"slalom"), ("tire", r"\bgum[aeu]\b|pacejk"))


def plain(text: str) -> str:
    s = str(text or "").lower().replace("đ", "dj").replace("−", "-")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    return " ".join(re.sub(r"[^a-z0-9.+\-% ]", " ", s).split())


def number(text: str) -> float | None:
    s = plain(text)
    m = re.search(r"(?<![a-z0-9])([+-]?\d+(?:\.\d+)?)", s)
    if m:
        value = float(m.group(1))
        return -value if re.search(r"\bminus\s+" + re.escape(m.group(1)), s) else value
    total, seen = 0.0, False
    words = s.split()
    for w in words:
        if w in UNITS:
            total, seen = total + UNITS[w], True
        elif seen and w not in ("i",):
            break
    if not seen:
        return None
    if re.search(r"\bi po\b|\bipo\b", s):
        total += 0.5
    return -total if "minus" in words else total


def topic_of(text: str) -> str:
    s = plain(text)
    return _pick(TOPICS, s)


def _pick(table, s: str) -> str:
    return next((name for name, rule in table if re.search(rule, s)), "")


def _setting(s: str) -> tuple[str, float] | None:
    for name, rule in PARAMS:
        m = re.search(rule, s)
        if m:
            value = number(s[m.end():])
            if value is not None:
                return name, value
    return None


def parse(text: str) -> dict:
    s = plain(text)
    if re.search(r"\b(wizard|vizard|carobnjak)\b", s):
        if re.search(r"\b(prekini|zatvori|odustani)\b", s):
            return {"op": "wizard_stop"}
        return {"op": "wizard", "topic": topic_of(s)}
    if re.search(r"\buvezi\b", s):
        return {"op": "import", "what": "tire" if re.search(r"\bgum|\bttc\b", s) else "points",
                "from": "inventor" if re.search(r"\binventor", s) else "file"}
    if re.search(r"\b(napravi|nacrtaj|modeluj|izmodeluj)\b.*\b(uspravnik|nosac\w* tocka|upright)", s):
        return {"op": "upright", "axle": "rear" if re.search(r"\bzadnj|\bpozadi", s) else "front"}
    if re.search(r"\b(design|dizajn)\w* (izvestaj|report|riport)", s):
        return {"op": "design", "export": bool(re.search(r"\b(izvezi|eksportuj|exportuj|sacuvaj|napravi pdf)\b", s))}
    if re.search(r"\bobjasni mi\b", s):
        return {"op": "explain"}
    if re.search(r"\b(?:popis|lista|spisak) delova\b|\bbom\b|\bsastavnic", s):
        return {"op": "parts", "export": bool(re.search(r"\bizvez|\bizvoz", s))}
    if re.search(r"\b(izvezi|eksportuj|exportuj)\b", s):
        return {"op": "export", "sheet": bool(re.search(r"setup sheet|setap sheet|\bsheet\b", s))}
    if re.search(r"setup sheet|setap sheet", s):
        return {"op": "sheet"}
    if re.search(r"\b(izracunaj|proracunaj|proracun)\b", s) and topic_of(s):
        return {"op": "calc", "id": topic_of(s)}
    axle = "rear" if re.search(r"\bzadnj|\bpozadi", s) and not re.search(r"stabiliz|oprug", s) else "front"
    m = re.search(r"(?:uporedi|poredi)\s+(?:setup\w*|setap\w*|podesavanj\w+)?\s*([a-z0-9_-]+)\s+(?:i|sa|s)\s+(?:setup\w*\s+|setap\w*\s+)?([a-z0-9_-]+)", s)
    if m:
        return {"op": "compare", "a": m.group(1), "b": m.group(2)}
    m = re.search(r"(?:sacuvaj|snimi)\b.*?\bkao\s+(?:setup\s+|setap\s+)?([a-z0-9_-]+)", s)
    if m:
        return {"op": "save", "name": m.group(1)}
    m = re.search(r"(?:ucitaj|otvori)\s+(?:setup|setap|podesavanj\w+)\s+([a-z0-9_-]+)", s)
    if m:
        return {"op": "load", "name": m.group(1)}
    change = re.search(r"\b(povecaj|smanji|postavi|stavi|promeni|podigni|spusti)\b", s)
    found = _setting(s)
    if change:
        if not found:
            return {"op": "unknown", "why": "Nedostaje parametar ili vrednost, na primer: povećaj caster na 6 stepeni."}
        name, value = found
        by = bool(re.search(r"\bza\s+(minus\s+)?[+-]?[\d a-z]", s)) and not re.search(r"\bna\s+(minus\s+)?([+-]?\d|" + "|".join(UNITS) + ")", s)
        if by:
            value = -abs(value) if change.group(1) in ("smanji", "spusti") else abs(value)
        order = {"op": "change", "key": name, "value": value, "relative": by, "axle": axle}
        if by and name != "ackermann" and re.search(r"%|\bposto\b|\bprocen", s):
            order["percent"] = True
        return order
    if re.search(r"vrati|ponisti", s):
        return {"op": "undo"}
    if re.search(r"primeni|prihvati", s):
        return {"op": "apply"}
    if re.search(r"sv[ei] (probleme|scenarije|provere)|proveri (setup|setap|sve)", s):
        return {"op": "check"}
    event = _pick(EVENTS, s)
    if event and not re.search(r"a[ck]+erman\w* za skid", s):
        return {"op": "event", "event": event, "with": {found[0]: found[1]} if found else {}}
    view = _pick(VIEWS, s)
    if view:
        return {"op": "view", "view": view}
    scene = _pick(SCENES, s)
    if scene:
        return {"op": "scenario", "scenario": scene}
    if re.search(r"vesanj|ovesenj|kinematik|geometrij|3d|prikazi", s):
        return {"op": "view", "view": "suspension"}
    return {"op": "unknown", "why": "Ne razumem komandu za Formula modul."}
