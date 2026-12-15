from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime

DAYS = ("ponedeljak", "utorak", "sreda", "četvrtak", "petak", "subota", "nedelja")
DAYS_ON = ("u ponedeljak", "u utorak", "u sredu", "u četvrtak", "u petak", "u subotu", "u nedelju")
MONTHS = ("januar", "februar", "mart", "april", "maj", "jun", "jul", "avgust", "septembar", "oktobar", "novembar",
          "decembar")
_CYRILLIC = dict(zip("абвгдђежзијклљмнњопрстћуфхцчџш",
                     ("a", "b", "v", "g", "d", "dj", "e", "z", "z", "i", "j", "k", "l", "lj", "m", "n", "nj", "o", "p",
                      "r", "s", "t", "c", "u", "f", "h", "c", "c", "dz", "s")))
_ENDING = re.compile(r"(?<=[a-z0-9])-(?=(?:a|u|i|e|om|ov|ova|ovi|ju|jem)\b)")


def fold(text) -> str:
    s = "".join(_CYRILLIC.get(ch, ch) for ch in str(text or "").lower())
    s = s.replace("đ", "dj")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = _ENDING.sub("", s.replace("’", "'").replace("'", ""))
    return " ".join(re.sub(r"[^a-z0-9%+*/.,=-]", " ", s).split())


def words(text) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", fold(text)) if w]


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def count(n: int, one: str, few: str, many: str) -> str:
    return f"{n} {plural(n, one, few, many)}"


def number(value: float, digits: int = 1) -> str:
    text = f"{value:.{digits}f}"
    if digits:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def duration(minutes: float) -> str:
    total = max(0, int(minutes))
    days, rest = divmod(total, 1440)
    hours, mins = divmod(rest, 60)
    parts = []
    if days:
        parts.append(count(days, "dan", "dana", "dana"))
    if hours:
        parts.append(count(hours, "sat", "sata", "sati"))
    if not days and (mins or not hours):
        parts.append(count(mins, "minut", "minuta", "minuta"))
    return " i ".join(parts)


def long_date(day: date) -> str:
    return f"{DAYS[day.weekday()]}, {day.day}. {MONTHS[day.month - 1]} {day.year}."


def day_word(day: date, today: date) -> str:
    near = {0: "danas", 1: "sutra", 2: "prekosutra"}.get((day - today).days)
    return near or f"{DAYS_ON[day.weekday()]} {day.day}.{day.month}."


def ago(when: datetime, now: datetime) -> str:
    return f"pre {duration((now - when).total_seconds() / 60)}"


def join(items: list[str]) -> str:
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " i " + items[-1] if items else ""


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]
