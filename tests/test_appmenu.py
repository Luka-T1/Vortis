import pytest

from core import appmenu


def test_classify_known_and_unknown():
    assert appmenu.classify("chrome.exe") == "browser"
    assert appmenu.classify("Inventor.exe") == "inventor"
    assert appmenu.classify("unknown.exe") == "default"
    assert appmenu.classify("") == "default"


def test_parse_combo():
    assert appmenu.parse("ctrl+shift+t") == [0x11, 0x10, ord("T")]
    assert appmenu.parse("f6") == [0x75]
    assert appmenu.parse("ctrl+`") == [0x11, 0xC0]


def test_parse_rejects_unknown_key():
    with pytest.raises(ValueError):
        appmenu.parse("ctrl+bogus")


def test_every_set_parses_and_fits_the_wheel():
    for kind, entries in appmenu.SETS.items():
        assert 1 <= len(entries) <= 7, kind
        for label, combo in entries:
            assert label and len(label) <= 13, (kind, label)
            assert appmenu.parse(combo), (kind, combo)
    assert set(appmenu.APPS.values()) <= set(appmenu.SETS)
    assert set(appmenu.SETS) <= set(appmenu.TITLES)
