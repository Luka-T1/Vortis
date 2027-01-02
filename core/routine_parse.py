"""Turn one spoken English sentence into a routine for core/routines."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

DAYS = {"monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5,
        "saturday": 6, "sunday": 7, "mon": 1, "tue": 2, "tues": 2, "wed": 3, "thu": 4,
        "thur": 4, "thurs": 4, "fri": 5, "sat": 6, "sun": 7}
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10,
         "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60}

CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?"
RE_AT = re.compile(r"\b(?:at|@)\s+" + CLOCK + r"(?![\d%])|\b" + r"(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?=\W|$)"
                   + r"|\b(?:at\s+)?(noon|midday|midnight)\b")
RE_IN = re.compile(r"\bin\s+((?:an?\s+)?half(?:\s+an?)?(?=\s+hour)|\d+|an?|one|two|three|five|ten|fifteen|twenty|thirty|forty-five)"
                   r"(\s+and\s+a\s+half)?\s*(minutes?|mins?|hours?|hrs?)(\s+and\s+a\s+half)?\b")
RE_EVERY = re.compile(r"\bevery\s+(\d+|two|three|five|ten|fifteen|twenty|thirty|forty-five|sixty)?\s*"
                      r"(minutes?|mins?|hours?|hrs?)\b")
RE_BETWEEN = re.compile(r"\b(?:between|from)\s+(\d{1,2}(?:[:.]\d{2})?)\s*(?:and|to|-|until|till)\s*"
                        r"(\d{1,2}(?:[:.]\d{2})?)")
RE_MONTH = re.compile(r"\b(?:on\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+)?of\s+(?:every|each|the)\s+month\b"
                      r"|\b(?:every|each)\s+month\s+on\s+the\s+(\d{1,2})(?:st|nd|rd|th)?\b"
                      r"|\b(?:on\s+)?the\s+(last)\s+day\s+of\s+(?:every|each|the)\s+month\b|\b(monthly)\b")
RE_DAYS = re.compile(r"\b(?:on\s+|every\s+|each\s+)?((?:(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|satur|sun)"
                     r"(?:day)?s?)(?:\s*(?:,|and|&|or)\s*(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|satur|sun)(?:day)?s?)*)\b")
RE_WEEKDAYS = re.compile(r"\b(?:on\s+|every\s+)?(week\s?days?|work\s?days?|working days)\b")
RE_WEEKENDS = re.compile(r"\b(?:on\s+|every\s+|at\s+)?(weekends?)\b")
RE_DAILY = re.compile(r"\b(every\s?day|daily|each day|every (?:morning|evening|night|afternoon))\b")
RE_TOMORROW = re.compile(r"\btomorrow(?:\s+(morning|afternoon|evening|night))?\b")
RE_TODAY = re.compile(r"\b(today|tonight|this (?:morning|afternoon|evening))\b")
RE_STARTUP = re.compile(r"\b(?:at|on)\s+start(?:up)?\b|\bwhen (?:you|vortis|the app|the computer|my pc|i) "
                        r"(?:start|starts|turn on|boot|log in|wake up)\b")
RE_IDLE = re.compile(r"\b(?:when|if|after) i(?:'m| am| have been| was)? (?:idle|quiet|silent)"
                     r"(?:\s+for\s+(\d+)\s*(?:minutes?|mins?))?")
RE_LEAD = re.compile(r"^(?:(?:hey\s+)?(?:jarvis|vortis)[,\s]+)?(?:please\s+)?(?:can you\s+|could you\s+)?"
                     r"(?:set (?:up )?(?:a )?(?:routine|reminder)\s*(?:to|that|which)?\s*|"
                     r"make (?:a )?routine\s*(?:to|that)?\s*|create (?:a )?routine\s*(?:to|that)?\s*)?")
RE_REMIND = re.compile(r"^(?:remind me|remember to remind me)\b\s*(?:to|that|about|of)?\s*")
RE_LATE = re.compile(r"\b(tonight|(?:this|every|each|tomorrow|in the|at|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\s+"
                     r"(afternoon|evening|night))\b(?!')")
PERIOD = {"morning": "08:00", "afternoon": "14:00", "evening": "19:00", "night": "21:00", "tonight": "20:00"}


def _num(word: str) -> int:
    word = word.strip().lower()
    return int(word) if word.isdigit() else WORDS.get(word, 1)


def _bare(m, s: str) -> bool:
    if "day" in m.group(1) or re.match(r"(?:on|every|each)\b", m.group(0)) or len(_days(m.group(1))) > 1:
        return False
    return not re.match(r"\s*(?:$|at\b|@|\d)", s[m.end():])


def _clock(h: str, m: str | None, mer: str | None) -> str:
    hour, minute = int(h), int(m or 0)
    mer = (mer or "").replace(".", "")
    if mer == "pm" and hour < 12:
        hour += 12
    if mer == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"{h}:{m or '00'} is not a time of day")
    return f"{hour:02d}:{minute:02d}"


def _hhmm(text: str) -> str:
    h, _, m = text.replace(".", ":").partition(":")
    return _clock(h, m or None, None)


def _days(text: str) -> list[int]:
    out = set()
    for word in re.findall(r"[a-z]+", text):
        if word in ("and", "or"):
            continue
        key = word.rstrip("s") if word.rstrip("s") in DAYS else word
        key = key.replace("day", "") if key not in DAYS else key
        for name, num in DAYS.items():
            if key and (key == name or (len(key) >= 3 and name.startswith(key))):
                out.add(num)
                break
    return sorted(out)


def parse(sentence: str, now: datetime | None = None) -> dict:
    """Routine args for actions/routines (kind, text, name plus WHEN fields). 'when' is
    empty in the result when the sentence names no time the parser understands."""
    now = now or datetime.now().astimezone()
    raw = " ".join(str(sentence or "").split())
    s = raw.lower().replace("’", "'")
    spans: list[tuple[int, int]] = []
    when: dict = {}

    def take(m):
        spans.append(m.span())
        return m

    time_of_day = None
    m = RE_AT.search(s)
    if m:
        take(m)
        if m.group(7):
            time_of_day = "00:00" if m.group(7) == "midnight" else "12:00"
        elif m.group(1):
            time_of_day = _clock(m.group(1), m.group(2), m.group(3))
        else:
            time_of_day = _clock(m.group(4), m.group(5), m.group(6))
        late, hour = RE_LATE.search(s), int(time_of_day[:2])
        if late and m.group(1) and not m.group(3) and "morning" not in s:
            if (1 if late.group(2) in ("afternoon", "evening") else 5) <= hour < 12:
                time_of_day = f"{hour + 12}{time_of_day[2:]}"

    if (m := RE_STARTUP.search(s)):
        take(m)
        when = {"on": "startup"}
    elif (m := RE_IDLE.search(s)):
        take(m)
        when = {"on": "idle", "idle_minutes": int(m.group(1) or 15)}
    elif (m := RE_IN.search(s)):
        take(m)
        n = 0.5 if "half" in m.group(1) else _num(m.group(1)) + (0.5 if m.group(2) or m.group(4) else 0)
        delta = timedelta(hours=n) if m.group(3).startswith("h") else timedelta(minutes=n)
        when = {"at": (now + delta).strftime("%Y-%m-%d %H:%M")}
    elif (m := RE_EVERY.search(s)):
        take(m)
        n = _num(m.group(1) or "1")
        when = {"every_minutes": max(5, n * 60 if m.group(2).startswith("h") else n)}
        if (b := RE_BETWEEN.search(s)):
            take(b)
            when["between"] = f"{_hhmm(b.group(1))}-{_hhmm(b.group(2))}"
    elif (m := RE_MONTH.search(s)):
        take(m)
        day = m.group(1) or m.group(2) or ("31" if m.group(3) else "1")
        when = {"monthly_day": int(day), "time": time_of_day or "09:00"}
    else:
        days, dated = None, RE_TOMORROW.search(s) or RE_TODAY.search(s)
        if (m := RE_WEEKDAYS.search(s)):
            take(m)
            days = [1, 2, 3, 4, 5]
        elif (m := RE_WEEKENDS.search(s)):
            take(m)
            days = [6, 7]
        elif (m := next((d for d in RE_DAYS.finditer(s) if _days(d.group(1)) and not _bare(d, s)), None)) and not (
                dated and not re.search(r"^(?:every|each)\b|days\b", m.group(0))):
            take(m)
            days = _days(m.group(1))
        daily = RE_DAILY.search(s)
        if daily:
            take(daily)
            word = daily.group(1).split()[-1]
            time_of_day = time_of_day or PERIOD.get(word)
        if days or daily:
            when = {"time": time_of_day or "09:00"}
            if days:
                when["days"] = days
        else:
            tomorrow, today = RE_TOMORROW.search(s), RE_TODAY.search(s)
            if tomorrow:
                take(tomorrow)
                at = time_of_day or PERIOD.get(tomorrow.group(1) or "", "09:00")
                base = now + timedelta(days=1)
            elif today or time_of_day:
                if today:
                    take(today)
                word = today.group(1).split()[-1] if today else ""
                at = time_of_day or PERIOD.get(word, "")
                base = now
            else:
                at = ""
            if at:
                h, mm = map(int, at.split(":"))
                target = base.replace(hour=h, minute=mm, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)
                when = {"at": target.strftime("%Y-%m-%d %H:%M")}

    rest = s
    for a, b in sorted(spans, reverse=True):
        rest = rest[:a] + " " + rest[b:]
    rest = " ".join(rest.split())
    lead = RE_LEAD.match(rest)
    reminder = bool(lead and "reminder" in lead.group(0))
    rest = rest[lead.end():] if lead else rest
    remind = RE_REMIND.match(rest)
    if remind:
        rest = rest[remind.end():]
    rest = re.sub(r"^(?:to|that|and|then|,)\s+", "", rest)
    rest = re.sub(r"\s+(?:please|for me)$", "", rest).strip(" ,.;:!?-")
    rest = re.sub(r"\b(?:on|at|every)\s*$", "", rest).strip(" ,.;:!?-")
    background = bool(re.search(r"\b(?:background|research|look into|dig into)\b", rest))
    rest = re.sub(r"\s*\bin the background\b", "", rest).strip(" ,.;:!?-")
    kind = "say" if remind or reminder else ("task" if background else "prompt")
    text = rest[:1].upper() + rest[1:] if rest else ""
    if kind == "say" and text:
        text = f"Reminder: {text}."
    name = (rest[:1].upper() + rest[1:])[:60] if rest else "Routine"
    return {"kind": kind, "text": text, "name": name, **when, "when": bool(when)}


AI_PROMPT = (
    "Turn the user's sentence into a routine for a voice assistant. Reply with JSON only: "
    '{"kind": "say" | "prompt" | "task", "text": what to say or do, "name": a short name, '
    'and exactly one way to say when: "at": "YYYY-MM-DD HH:MM" for once; "time": "HH:MM" with optional '
    '"days": [1-7, 1 = Monday] to repeat; "monthly_day": 1-31 with "time"; "every_minutes" with optional '
    '"between": "HH:MM-HH:MM"; or "on": "startup" | "idle"}. '
    "say = a fixed reminder spoken as is, prompt = an instruction carried out at that time, "
    "task = a long background job. Now is {now}. Sentence: {sentence}")


def parse_with_model(sentence: str, now: datetime | None = None) -> dict:
    result = parse(sentence, now)
    if result["when"] and result["text"]:
        return result
    try:
        from core import gemini
        now = now or datetime.now().astimezone()
        data = gemini.as_json(AI_PROMPT.replace("{now}", now.strftime("%A %Y-%m-%d %H:%M"))
                              .replace("{sentence}", sentence), tier=gemini.FAST, default=None)
    except Exception:
        data = None
    if isinstance(data, dict) and any(data.get(k) for k in ("at", "time", "monthly_day", "every_minutes", "on")):
        data.setdefault("kind", result["kind"])
        data.setdefault("text", result["text"])
        data.setdefault("name", data.get("text") or result["name"])
        data["when"] = True
        return data
    return result
