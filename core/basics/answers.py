from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from core.basics import machine, wording
from core.basics.match import ACT, Hit
from core.basics.wording import count, number

CPU_HIGH, RAM_HIGH, TEMP_HIGH, DISK_LOW_GB, BATTERY_LOW = 90.0, 90.0, 92.0, 10.0, 15


def _now() -> datetime:
    return datetime.now().astimezone()


def _ram(m: dict) -> str:
    return f"{number(m['percent'], 0)} % ({number(m['used'])} od {number(m['total'])} GB)"


def _battery(b: dict | None) -> str:
    if b is None:
        return "ovaj računar nema bateriju"
    text = f"baterija je na {b['percent']} % i " + ("laptop je na punjaču" if b["plugged"] else "laptop nije na punjaču")
    if b["minutes"]:
        text += f", ostalo je oko {wording.duration(b['minutes'])}"
    return text


def health(args: dict) -> str:
    pool = ThreadPoolExecutor(3)
    try:
        net, temp = pool.submit(machine.online), pool.submit(machine.temperature)
        load, ram, disks, power = machine.cpu(), machine.memory(), machine.disks(), machine.battery()
        up = net.result(timeout=3)
        try:
            heat = temp.result(timeout=2.5)
        except Exception:
            heat = None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    bad = []
    if load >= CPU_HIGH:
        bad.append("procesor je skoro potpuno opterećen")
    if ram["percent"] >= RAM_HIGH:
        bad.append("memorija je skoro puna")
    bad += [f"na disku {d['name']} je ostalo malo mesta" for d in disks if d["free"] < DISK_LOW_GB]
    if heat is not None and heat >= TEMP_HIGH:
        bad.append("procesor je pregrejan")
    if power and not power["plugged"] and power["percent"] <= BATTERY_LOW:
        bad.append("baterija je skoro prazna")
    if not up:
        bad.append("nema interneta")
    head = "Sistem je u redu, ser." if not bad else f"Pažnja, ser: {wording.join(bad)}."
    parts = [f"Procesor je opterećen {number(load, 0)} %", f"memorija je zauzeta {_ram(ram)}"]
    parts += [f"na disku {d['name']} je slobodno {number(d['free'], 0)} od {number(d['total'], 0)} GB" for d in disks]
    parts.append(f"temperatura procesora je {number(heat, 0)} °C" if heat is not None else "temperaturu procesora računar ne daje")
    parts.append(_battery(power))
    parts.append("internet radi" if up else "internet ne radi")
    parts.append(f"računar je upaljen {wording.duration(machine.uptime_minutes())}")
    return f"{head} {', '.join(parts)}."


def cpu(args: dict) -> str:
    return f"Procesor je trenutno opterećen {number(machine.cpu(), 0)} %, ser."


def memory(args: dict) -> str:
    m = machine.memory()
    return (f"Zauzeto je {number(m['used'])} od ukupno {number(m['total'])} GB memorije, to je {number(m['percent'], 0)} %, "
            f"a slobodno je {number(m['free'])} GB, ser.")


def disk(args: dict) -> str:
    rows = machine.disks()
    if not rows:
        return "Ne vidim nijedan lokalni disk, ser."
    return "; ".join(f"na disku {d['name']} je slobodno {number(d['free'], 0)} od {number(d['total'], 0)} GB, zauzeto je "
                     f"{number(d['percent'], 0)} %" for d in rows).replace("na", "Na", 1) + ", ser."


def temperature(args: dict) -> str:
    heat = machine.temperature()
    if heat is None:
        return "Ovaj računar ne daje temperaturu procesora programima, pa ne mogu da je pročitam, ser."
    note = " To je previsoko, proverite hlađenje." if heat >= TEMP_HIGH else ""
    return f"Temperatura procesora je {number(heat, 0)} °C, ser.{note}"


def battery(args: dict) -> str:
    return wording.capital(_battery(machine.battery())) + ", ser."


def plugged(args: dict) -> str:
    b = machine.battery()
    if b is None:
        return "Ovaj računar nema bateriju, stalno je na struji, ser."
    if b["plugged"]:
        return f"Da, laptop je na punjaču, baterija je na {b['percent']} %, ser."
    return f"Ne, laptop nije na punjaču, radi na bateriji koja je na {b['percent']} %, ser."


def network(args: dict) -> str:
    if machine.online():
        name = machine.network_name()
        return "Da, internet radi" + (f", povezani ste preko veze {name}" if name else "") + ", ser."
    return "Ne, internet trenutno ne radi, ser."


def uptime(args: dict) -> str:
    began = machine.started_at()
    return (f"Računar je upaljen {wording.duration(machine.uptime_minutes())}, od {began.day}.{began.month}. u {began:%H:%M}, ser.")


def process_count(args: dict) -> str:
    n = machine.process_count()
    return f"Trenutno {wording.plural(n, 'je pokrenut', 'su pokrenuta', 'je pokrenuto')} {count(n, 'proces', 'procesa', 'procesa')}, ser."


def _cpu_names(limit: int) -> str:
    return wording.join([f"{machine.nice(n)} {number(v, 0 if v >= 10 else 1)} %" for n, v in machine.top_cpu()[:limit]])


def _memory_names(limit: int) -> str:
    return wording.join([f"{machine.nice(n)} {number(v)} GB" for n, v in machine.top_memory()[:limit]])


def top_cpu(args: dict) -> str:
    return f"Procesor trenutno najviše opterećuju: {_cpu_names(3)}, ser."


def top_memory(args: dict) -> str:
    return f"Najviše memorije troše: {_memory_names(3)}, ser."


def top_all(args: dict) -> str:
    return f"Procesor najviše opterećuju {_cpu_names(3)}, a memoriju {_memory_names(3)}, ser."


def version(args: dict) -> str:
    v = machine.version()
    if not v["commit"]:
        return "Ne mogu da pročitam verziju iz gita, ser."
    return f"Pokrenuta je verzija {v['commit']} od {v['day']} sa grane {v['branch'] or 'bez imena'}, ser."


def switches(args: dict) -> str:
    from core import inputlock, send_guard

    off = bool(send_guard.switch_reason())
    sending = "Slanje poruka je isključeno, ništa se ne šalje" if off else "Slanje poruka je uključeno"
    lock = "Face Lock trenutno zaključava ulaz" if inputlock.held() else "Face Lock trenutno ne zaključava ulaz"
    return f"{sending}. {lock}, ser."


def clock(args: dict) -> str:
    return f"Sada je {_now():%H:%M}, ser."


def today(args: dict) -> str:
    return f"Danas je {wording.long_date(_now().date())}"


def _day(args: dict) -> date:
    now = _now().date()
    if "weekday" in args:
        return now + timedelta(days=(args["weekday"] - now.weekday()) % 7)
    return now + timedelta(days=int(args.get("offset") or 0))


def weekday(args: dict) -> str:
    offset = int(args.get("offset") or 0)
    day = _day(args)
    word = {0: "Danas je", 1: "Sutra je", 2: "Prekosutra je", -1: "Juče je bio dan"}.get(offset, "To je")
    return f"{word} {wording.DAYS[day.weekday()]}, {day.day}. {wording.MONTHS[day.month - 1]}, ser."


def new_year(args: dict) -> str:
    now = _now().date()
    left = (date(now.year + 1, 1, 1) - now).days
    return f"Do Nove godine {wording.plural(left, 'je ostao', 'su ostala', 'je ostalo')} {count(left, 'dan', 'dana', 'dana')}, ser."


def weather(args: dict) -> str | None:
    if "weekday" in args:
        return None
    from actions.weather_report import _remembered_city
    from core import weather_met

    city = _remembered_city()
    if not city:
        return None
    facts = weather_met.forecast_days(city)
    days = facts["daily"]
    offset = int(args.get("offset") or 0)
    if not 0 <= offset < len(days):
        return None
    d = days[offset]
    rain = f"padavina oko {number(d['rain_mm'])} mm" if d["rain_mm"] else "bez padavina"
    span = f"od {number(d['min_c'], 0)} do {number(d['max_c'], 0)} °C, {rain}"
    if offset:
        return f"{wording.capital(wording.day_word(_day(args), _now().date()))} u mestu {facts['place']}: {span}, ser."
    now = facts["now"]
    return f"U mestu {facts['place']} je sada {number(now['temp_c'], 0)} °C, danas {span}, ser."


def _events(entry: dict | None) -> list[dict]:
    out = []
    for event in (entry or {}).get("events") or []:
        try:
            out.append({"title": event["title"], "start": datetime.fromisoformat(event["start"]).astimezone()})
        except (KeyError, ValueError):
            continue
    return sorted(out, key=lambda e: e["start"])


def _clock_of(start: datetime) -> str:
    return "ceo dan" if (start.hour, start.minute) == (0, 0) else f"u {start:%H:%M}"


def agenda_day(args: dict) -> str:
    from core import agenda

    day, now = _day(args), _now()
    word = wording.day_word(day, now.date())
    entry = agenda.load(day)
    if entry is None:
        return f"{wording.capital(word)} nemate ništa u agendi, ser. Za taj dan još nema podataka od Dueta."
    events, todo = _events(entry), entry.get("todoist_due") or []
    if events:
        listed = wording.join([f"{e['title']} {_clock_of(e['start'])}" for e in events])
        text = f"{wording.capital(word)} imate {count(len(events), 'događaj', 'događaja', 'događaja')}: {listed}."
    else:
        text = f"{wording.capital(word)} nemate zakazanih događaja, ser."
    if todo:
        late = sum(bool(t.get("overdue")) for t in todo)
        names = wording.join([f"„{t['title']}“" for t in todo[:2]])
        text += f" U Todoistu {wording.plural(len(todo), 'je', 'su', 'je')} {count(len(todo), 'zadatak', 'zadatka', 'zadataka')}"
        text += f", od toga {late} {wording.plural(late, 'kasni', 'kasne', 'kasni')}" if late else ""
        text += f": {names}" + (f" i još {len(todo) - 2}" if len(todo) > 2 else "") + "."
    return text


def next_event(args: dict) -> str:
    from core import agenda

    now = _now()
    ahead = sorted((e for entry in (agenda._read().get("days") or {}).values() for e in _events(entry) if e["start"] >= now),
                   key=lambda e: e["start"])
    if not ahead:
        return "U agendi nemate nijedan sledeći događaj, ser."
    first = ahead[0]
    return (f"Sledeći događaj je „{first['title']}“, {wording.day_word(first['start'].date(), now.date())} "
            f"{_clock_of(first['start'])}, ser.")


def notifications(args: dict) -> str:
    from core import notify_cache

    access = notify_cache.check_access()
    if access == "unavailable":
        return notify_cache.UNAVAILABLE
    if access == "denied":
        return notify_cache.DENIED
    rows = notify_cache.recent(60)
    if not rows:
        return "Nemate novih obaveštenja ni poruka u poslednja 24 sata, ser."
    waiting = [r for r in rows if r.get("kind") == "dm" and not r.get("answered")]
    from core import names

    people = list(dict.fromkeys(f"{r['app']}: {names.display_name(r['who'])}" for r in waiting))
    text = (f"U poslednja 24 sata {wording.plural(len(rows), 'stiglo je', 'stigla su', 'stiglo je')} "
            f"{count(len(rows), 'obaveštenje', 'obaveštenja', 'obaveštenja')}, ")
    if not waiting:
        return text + "nijedna poruka ne čeka vaš odgovor, ser."
    return text + f"na odgovor {wording.plural(len(waiting), 'čeka', 'čekaju', 'čeka')} {len(waiting)}: {wording.join(people[:3])}, ser."


def needs_reply(args: dict) -> str:
    from core import attention
    from core.basics import github_cache

    rows, _ = github_cache.items()
    now = _now()
    text = attention.spoken(attention.gather(now, rows or []), now)
    return text if rows is not None else text + " GitHub trenutno nije dostupan, pa njega nisam proverio."


def github(args: dict) -> str:
    from core.basics import github_cache

    rows, when = github_cache.items()
    if rows is None:
        return "GitHub trenutno nije dostupan i nemam ranije podatke, ser."
    now = _now()
    age = (now - when).total_seconds()
    stamp = "" if age < 180 else f" Podaci su stari {wording.duration(age / 60)}, GitHub se trenutno ne javlja."
    reviews = [r for r in rows if r["kind"] == "review"]
    if args.get("review"):
        if not reviews:
            return f"Nijedan pull request ne čeka vaš review, ser.{stamp}"
        return (f"Vaš review {wording.plural(len(reviews), 'čeka', 'čekaju', 'čeka')} {count(len(reviews), 'zahtev', 'zahteva', 'zahteva')}: "
                f"{wording.join([r['repo'] for r in reviews[:3]])}, ser.{stamp}")
    if not rows:
        return f"Na GitHubu nema ničega što vas čeka, ser.{stamp}"
    ci = sum(1 for r in rows if r["kind"] == "CI")
    text = f"Na GitHubu {wording.plural(len(rows), 'je', 'su', 'je')} {count(len(rows), 'stavka', 'stavke', 'stavki')}"
    text += f", od toga {ci} {wording.plural(ci, 'automatska provera', 'automatske provere', 'automatskih provera')}" if ci else ""
    text += f", a vaš review {wording.plural(len(reviews), 'čeka', 'čekaju', 'čeka')} {len(reviews)}" if reviews else ", nijedna ne traži vaš review"
    return f"{text}. Najnovije: {rows[0]['repo']}, {wording.ago(rows[0]['when'], now)}, ser.{stamp}"


def formula(args: dict) -> str:
    from core.formula.desk import desk

    return desk().command(args["text"])


def duet(args: dict) -> str:
    from core import duet_status

    now = _now()
    last = duet_status.last_answer()
    if last is None:
        return "Duet se još nijednom nije javio, ser."
    last = last.astimezone(now.tzinfo)
    when = f"{wording.day_word(last.date(), now.date())} u {last:%H:%M}" if last.date() == now.date() else f"{last:%d.%m.} u {last:%H:%M}"
    silent = now - last > duet_status.WARN_AFTER
    verdict = "Ćuti duže od 90 minuta, pa veza možda ne radi." if silent else "Veza radi."
    return f"Duet se poslednji put javio {when}, {wording.ago(last, now)}. {verdict}"


def _routine(question: str):
    def run(args: dict) -> str:
        from core import duet_results

        return duet_results.respond(question).text

    return run


def morning(args: dict) -> str:
    from core import duet_results

    question = args.get("question") or "jutarnji pregled"
    return duet_results.on_screen(question) or duet_results.respond("jutarnji pregled").text


def _report(name: str):
    def run(args: dict) -> str:
        from core import report_reader

        return report_reader.command(name, args)

    return run


def exam(args: dict) -> str:
    return _routine("kad je " + args.get("word", "kolokvijum"))(args)


def arithmetic(args: dict) -> str:
    return wording.capital(args["said"]) + ", ser."


def who(args: dict) -> str:
    return "Ja sam Vortis, vaš lični asistent na ovom računaru, ser."


def thanks(args: dict) -> str:
    return "Nema na čemu, ser."


READERS = {"health": health, "cpu": cpu, "memory": memory, "disk": disk, "temperature": temperature, "battery": battery,
           "plugged": plugged, "network": network, "uptime": uptime, "process_count": process_count, "top_cpu": top_cpu,
           "top_memory": top_memory, "top_all": top_all, "version": version, "switches": switches, "clock": clock, "date": today,
           "weekday": weekday, "new_year": new_year, "weather": weather, "agenda_day": agenda_day, "next_event": next_event,
           "notifications": notifications, "needs_reply": needs_reply, "github": github, "formula": formula, "duet": duet,
           "routines": _routine("koje rutine imam"), "hackathons": _routine("hakatoni"), "contests": _routine("konkursi"),
           "news": _routine("vesti"), "morning": morning, "exam": exam, "arithmetic": arithmetic, "who": who,
           "thanks": thanks, "report_read": _report("read"), "report_repeat": _report("repeat"),
           "report_yes": _report("yes"), "report_later": _report("later"),
           "report_stop": _report("stop"), "report_skip": _report("skip")}
TOOLS = {"open_app": lambda a: {"app_name": a["app_name"]}, "self_test": lambda a: {"text": a["text"]}, "basic_test": lambda a: {}}


def answer(hit: Hit) -> str | None:
    if hit.kind == ACT:
        raise ValueError(f"{hit.name} is an action")
    return READERS[hit.name](hit.args)


def tool_call(hit: Hit) -> tuple[str, dict]:
    if hit.name == "gesture_help":
        return "gesture_mode", {"help": True}
    return hit.name, TOOLS[hit.name](hit.args)
