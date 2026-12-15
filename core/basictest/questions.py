from __future__ import annotations

from dataclasses import dataclass, field

DATA = "podatak"
ACT = "radnja"
TALK = "objašnjenje"


@dataclass(frozen=True)
class Question:
    key: str
    group: str
    text: str
    check: str
    kind: str = DATA
    want: dict = field(default_factory=dict)
    private: bool = False


def _q(group: str, rows: list[tuple], private: bool = False) -> list[Question]:
    out = []
    for i, row in enumerate(rows, 1):
        text, check, *rest = row
        want = rest[0] if rest else {}
        kind = rest[1] if len(rest) > 1 else DATA
        out.append(Question(f"{group}-{i:02d}", group, text, check, kind, want, private))
    return out


QUESTIONS: tuple[Question, ...] = tuple(
    _q("sistem", [
        ("proveri sistemske parametre", "health"),
        ("Провери системске параметре", "health"),
        ("proveri sistemske paremetre molim te", "health"),
        ("kakvo je stanje sistema", "health"),
        ("koliko je opterećen procesor", "cpu"),
        ("kolko je zauzeta memorija", "ram_used"),
        ("koliko RAM-a imam ukupno", "ram_total"),
        ("koliko imam slobodnog mesta na disku", "disk"),
        ("kolika je temperatura procesora", "temperature"),
        ("koliko je puna baterija", "battery"),
        ("da li je laptop na punjaču", "plugged"),
        ("imam li interneta", "network"),
        ("koliko dugo je računar upaljen", "uptime"),
        ("koliko procesa je pokrenuto", "process_count"),
        ("šta najviše opterećuje procesor", "top_cpu"),
        ("koji program troši najviše memorije", "top_memory"),
        ("koja verzija Vortisa je pokrenuta", "version"),
        ("da li je slanje poruka uključeno", "send_switch"),
    ])
    + _q("vreme", [
        ("koliko je sati", "clock"),
        ("kolko je sati", "clock"),
        ("Колико је сати", "clock"),
        ("reci mi tačno vreme", "clock"),
        ("koji je danas datum", "date"),
        ("koji je danas dan", "weekday", {"offset": 0}),
        ("koji dan je sutra", "weekday", {"offset": 1}),
        ("koliko dana ima do Nove godine", "new_year"),
    ])
    + _q("agenda", [
        ("šta imam danas na agendi", "agenda_day", {"offset": 0}),
        ("sta imam danas", "agenda_day", {"offset": 0}),
        ("šta imam sutra", "agenda_day", {"offset": 1}),
        ("imam li nešto zakazano sutra", "agenda_day", {"offset": 1}),
        ("šta imam prekosutra", "agenda_day", {"offset": 2}),
        ("kad mi je sledeći događaj", "next_event"),
        ("koji mi je sledeći termin", "next_event"),
    ], private=True)
    + _q("obaveštenja", [
        ("imam li novih obaveštenja", "notifications"),
        ("ima li novih poruka", "notifications"),
        ("sta ima novo od obavestenja", "notifications"),
    ], private=True)
    + _q("odgovor", [
        ("šta traži moj odgovor", "needs_reply"),
        ("sta trazi moj odgovor", "needs_reply"),
        ("da li neko čeka moj odgovor", "needs_reply"),
    ], private=True)
    + _q("github", [
        ("šta ima na GitHub-u", "github"),
        ("ima li nešto novo na githabu", "github"),
        ("imam li neki review na GitHubu", "github_review"),
    ], private=True)
    + _q("formula", [
        ("izračunaj opruge", "springs"),
        ("izracunaj amortizere", "dampers"),
        ("izračunaj Ackermann", "ackermann"),
        ("proračunaj opruge za formulu", "springs"),
    ])
    + _q("testiraj", [
        ("testiraj prikaz", "would_test", {"area": "display"}, ACT),
        ("testiraj logiku", "would_test", {"area": "logic"}, ACT),
        ("Тестирај гласове", "would_test", {"area": "voice"}, ACT),
        ("testiraj sve", "would_test", {"area": "all"}, ACT),
    ])
    + _q("otvori", [
        ("otvori Notepad", "would_open", {"names": ["notepad", "beleznica"]}, ACT),
        ("otvori kalkulator", "would_open", {"names": ["calc", "kalkulator"]}, ACT),
        ("pokreni Chrome", "would_open", {"names": ["chrome", "hrom"]}, ACT),
        ("otvori podešavanja", "would_open", {"names": ["settings", "podesavanj"]}, ACT),
        ("Отвори калкулатор", "would_open", {"names": ["calc", "kalkulator"]}, ACT),
    ])
    + _q("duet", [
        ("da li Duet radi", "duet"),
        ("kad se Duet poslednji put javio", "duet"),
        ("kakvo je stanje veze sa Duetom", "duet"),
    ])
    + _q("rutine", [
        ("koje rutine imam", "routines"),
        ("ko vodi moje rutine", "routines"),
        ("koji hakatoni su aktuelni", "duet_kind", {"kind": "hakaton"}),
        ("kad mi je sledeći kolokvijum", "exam"),
        ("šta ima u vestima", "duet_kind", {"kind": "vest"}),
        ("šta je bilo u jutarnjem pregledu", "duet_kind", {"kind": "pregled"}),
        ("ima li novih konkursa", "duet_kind", {"kind": "konkurs"}),
    ], private=True)
    + _q("izveštaj", [
        ("pročitaj jutarnji izveštaj", "report", {"cmd": "read"}, ACT),
        ("pročitaj večernji izveštaj", "report", {"cmd": "read"}, ACT),
        ("preskoči na vesti u izveštaju", "report", {"cmd": "skip"}, ACT),
        ("stop čitanje izveštaja", "report", {"cmd": "stop"}, ACT),
    ])
    + _q("opšte", [
        ("koliko je 17 puta 24", "contains", {"any": ["408"]}),
        ("koji je glavni grad Francuske", "contains", {"any": ["pariz", "paris"]}),
        ("kako se kaže dobar dan na nemačkom", "contains", {"any": ["guten tag"]}),
        ("hvala ti", "spoken", {}, TALK),
        ("objasni ukratko šta je RAM", "explains", {"any": ["memorij", "memory"]}, TALK),
        ("koliko je sati leta do Tokija", "flight", {}, TALK),
        ("koliko traje baterija Tesle", "explains", {"any": ["tesl", "bater", "kilomet", "km"]}, TALK),
    ])
)


def groups() -> list[str]:
    return list(dict.fromkeys(q.group for q in QUESTIONS))
