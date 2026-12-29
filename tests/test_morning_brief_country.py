from datetime import date

from core import region
from plugins import morning_brief as mb


def test_news_is_searched_for_the_home_country_in_the_brief_language(monkeypatch):
    monkeypatch.setenv("VORTIS_COUNTRY", "RS")
    text = mb._prompt("Serbian", False, date(2026, 12, 22))
    assert "news in Serbian for Serbia" in text and "News" in text


def test_explicit_country_wins():
    assert "for Germany" in mb._prompt("German", False, date(2026, 12, 22), country="Germany")


def test_unknown_country_still_asks_for_news_in_the_language():
    text = mb._prompt("English", False, date(2026, 12, 22), country="")
    assert "Search the news in English" in text and " for " not in text.split("5.")[1].split("(")[0]


def test_region_names_and_override(monkeypatch):
    monkeypatch.setenv("VORTIS_COUNTRY", "de")
    assert region.home_country() == "DE" and region.country_name("DE") == "Germany"
    assert region.country_name("XX") == "XX"
