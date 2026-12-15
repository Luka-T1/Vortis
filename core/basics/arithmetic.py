from __future__ import annotations

import re

SMALL = {"nula": 0, "jedan": 1, "jedna": 1, "jedno": 1, "dva": 2, "dve": 2, "tri": 3, "cetiri": 4, "pet": 5, "sest": 6, "sedam": 7,
         "osam": 8, "devet": 9, "deset": 10, "jedanaest": 11, "dvanaest": 12, "trinaest": 13, "cetrnaest": 14, "petnaest": 15,
         "sesnaest": 16, "sedamnaest": 17, "osamnaest": 18, "devetnaest": 19}
TENS = {"dvadeset": 20, "trideset": 30, "cetrdeset": 40, "pedeset": 50, "sezdeset": 60, "sedamdeset": 70, "osamdeset": 80,
        "devedeset": 90}
HUNDREDS = {"sto": 100, "stotinu": 100, "dvesta": 200, "dvesto": 200, "trista": 300, "tristo": 300, "cetiristo": 400, "petsto": 500,
            "seststo": 600, "sesto": 600, "sedamsto": 700, "osamsto": 800, "devetsto": 900}
OPS = (("podeljeno sa", "/"), ("podeljeno s", "/"), ("podeljeno", "/"), ("deljeno sa", "/"), ("deljeno", "/"), ("pomnozeno sa", "*"),
       ("puta", "*"), ("plus", "+"), ("minus", "-"), ("posto od", "%"), ("odsto od", "%"), ("procenata od", "%"), ("% od", "%"),
       ("x", "*"))
ASK = re.compile(r"^(?:(?:hej|vortis\w*|reci mi|reci|kazi mi|molim te|a|i)[ ,]+)*(?:koliko (?:je|iznosi|to|bude)|izracunaj(?: mi)?|kolko je) (.+?)"
                 r"(?:\s*=\s*|[ ,]+(?:ser|molim te|molim|vortis\w*))*$")


def number(text: str) -> float | None:
    s = text.strip()
    if re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        return float(s.replace(",", "."))
    total = part = 0
    rank = 4
    tokens = [t for t in s.split() if t != "i"]
    if not tokens:
        return None
    for token in tokens:
        if token in ("hiljadu", "hiljada", "hiljade"):
            total, part, rank = total + (part or 1) * 1000, 0, 4
        elif token in HUNDREDS and rank > 3:
            part, rank = part + HUNDREDS[token], 3
        elif token in TENS and rank > 2:
            part, rank = part + TENS[token], 2
        elif token in SMALL and rank > 1 and (rank > 2 or SMALL[token] < 10):
            part, rank = part + SMALL[token], 1
        else:
            return None
    return float(total + part)


def pretty(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def solve(folded: str) -> str | None:
    found = ASK.match(folded)
    if not found:
        return None
    body = f" {found.group(1)} "
    for word, sign in OPS:
        body = re.sub(rf"(?<![a-z]){re.escape(word)}(?![a-z])", f" {sign} ", body)
    parts = [p.strip() for p in re.split(r"\s+([-+*/%])\s+|(?<=\d)([-+*/])(?=\d)", body) if p and p.strip()]
    if len(parts) not in (3, 5) or any(p not in "+-*/%" for p in parts[1::2]):
        return None
    values = [number(p) for p in parts[0::2]]
    if any(v is None for v in values):
        return None
    signs = parts[1::2]
    said = pretty(values[0]) + "".join(f" {SAY[s]} {pretty(v)}" for s, v in zip(signs, values[1:]))
    if "%" in signs:
        if len(signs) != 1:
            return None
        return f"{said} je {pretty(values[0] * values[1] / 100)}"
    while signs:
        at = next((i for i, s in enumerate(signs) if s in "*/"), 0)
        a, b, sign = values[at], values[at + 1], signs[at]
        if sign == "/" and b == 0:
            return "deljenje nulom nije definisano"
        values[at:at + 2] = [a * b if sign == "*" else a / b if sign == "/" else a + b if sign == "+" else a - b]
        del signs[at]
    return f"{said} je {pretty(values[0])}"


SAY = {"+": "plus", "-": "minus", "*": "puta", "/": "podeljeno sa", "%": "posto od"}
