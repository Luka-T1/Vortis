import pytest

from core.basics.match import ACT, READ, match
from core.basictest.questions import QUESTIONS

NEEDS_MODEL = {"opšte-02", "opšte-03", "opšte-05", "opšte-06", "opšte-07"}

SAME = [
    ("proveri sistemske parametre", "health"), ("proveri sistemske paremetre molim te", "health"),
    ("Vortis, kakvo je stanje sistema", "health"), ("Провери системске параметре", "health"),
    ("koliko je opterećen procesor", "cpu"), ("koliki je cpu", "cpu"), ("koliko RAM-a je zauzeto", "memory"),
    ("koliko ima slobodne memorije", "memory"), ("koliko mesta ima na disku", "disk"),
    ("kolika je temperatura procesora", "temperature"), ("kolko je baterija puna", "battery"),
    ("da li je laptop na punjacu", "plugged"), ("imam li interneta", "network"),
    ("jesam li povezan na internet", "network"), ("koliko dugo je upaljen računar", "uptime"),
    ("koliko procesa je pokrenuto", "process_count"), ("šta najviše opterećuje procesor", "top_cpu"),
    ("koji program troši najviše memorije", "top_memory"), ("koja verzija Vortisa je pokrenuta", "version"),
    ("da li je slanje poruka uključeno", "switches"), ("koliko je sati", "clock"), ("kolko je sati", "clock"),
    ("Колико је сати", "clock"), ("koji je danas datum", "date"), ("šta imam danas", "agenda_day"),
    ("šta imam sutra", "agenda_day"), ("šta mi je sledeće", "next_event"), ("imam li novih obaveštenja", "notifications"),
    ("šta traži moj odgovor", "needs_reply"), ("ima li nečeg novog na gitu", "github"),
    ("da li Duet radi", "duet"), ("otvori Notepad", "open_app"), ("testiraj logiku", "self_test"),
    ("testiraj osnovno", "basic_test"),
]

OTHER = [
    "napiši esej o procesorima", "objasni kako radi RAM", "koliko traje baterija Tesle", "koliko je sati leta do Tokija",
    "koja je najbolja memorija za laptop", "kupi mi novi disk", "koliko košta novi procesor", "kako se menja baterija na telefonu",
    "napravi prezentaciju o temperaturi mora", "kolika je temperatura na Marsu", "koliko procesa ima u fotosintezi",
    "napiši mejl profesoru da kasnim sutra", "pošalji poruku Marku koliko je sati", "podseti me sutra u pet",
    "dodaj događaj u agendu za petak", "obriši sve iz agende", "otkaži sastanak sutra",
    "šta misliš o GitHubu kao firmi", "napravi novi repozitorijum na GitHubu", "napiši kod koji meri opterećenje procesora",
    "koliko je sati trajao drugi svetski rat", "koji je danas praznik u Japanu", "koliko dana ima februar",
    "kada je rođen Nikola Tesla", "otvori fajl sa prošlim izveštajem i sažmi ga", "otvori prozor jer je toplo",
    "isključi računar", "ugasi internet", "isključi slanje poruka", "uključi slanje poruka",
    "odgovori Marku na poruku", "pročitaj mi poruku od Ane i odgovori joj", "kako se testira softver",
    "testiraj mi znanje iz fizike", "koja je formula vode", "izračunaj platu za decembar", "ko je osnovao Duet Display",
    "nađi mi hotel u Beogradu za sutra", "šta je rutina u programiranju", "napravi rutinu za vežbanje",
    "zašto mi je procesor spor kad igram igrice", "uporedi bateriju iPhone i Samsung", "da li je Vortis pametniji od Siri",
    "prevedi koliko je sati na nemački", "koliko memorije ima Nintendo Switch", "koje vreme je bilo na dan venčanja",
]


def test_every_question_of_the_set_is_recognised_or_left_to_a_model():
    for q in QUESTIONS:
        hit = match(q.text)
        assert (hit is None) == (q.key in NEEDS_MODEL), (q.key, q.text, hit)


@pytest.mark.parametrize("text, name", SAME)
def test_ways_of_asking(text, name):
    hit = match(text)
    assert hit is not None and hit.name == name


@pytest.mark.parametrize("text", OTHER)
def test_unrelated_requests_are_left_alone(text):
    assert match(text) is None


def test_there_are_enough_unrelated_requests():
    assert len(set(OTHER)) >= 25


def test_only_actions_are_marked_as_actions():
    acts = {match(text).name for text, _ in SAME if match(text).kind == ACT}
    assert acts == {"open_app", "self_test", "basic_test"}
    assert match("koliko je sati").kind == READ


@pytest.mark.parametrize("text", ["", "   ", None, "?", "vortis"])
def test_nothing_is_made_out_of_nothing(text):
    assert match(text) is None
