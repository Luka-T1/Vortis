from datetime import datetime

import pytest

from core.routine_parse import parse

NOW = datetime(2026, 11, 25, 18, 0)


@pytest.mark.parametrize("sentence, at", [
    ("remind me in half an hour to call Ana", "2026-11-25 18:30"),
    ("remind me in an hour and a half to call Ana", "2026-11-25 19:30"),
    ("remind me in 2 and a half hours to call Ana", "2026-11-25 20:30"),
    ("remind me in an hour to call Ana", "2026-11-25 19:00"),
    ("remind me tonight at 8 to call Ana", "2026-11-25 20:00"),
    ("remind me at 8:30 in the evening to call Ana", "2026-11-25 20:30"),
    ("remind me tomorrow evening at 7 to train", "2026-11-26 19:00"),
    ("remind me at 5 tomorrow afternoon to train", "2026-11-26 17:00"),
    ("remind me tonight at 21:15 to train", "2026-11-25 21:15"),
    ("remind me tonight at 2 to train", "2026-11-26 02:00"),
    ("remind me tomorrow morning at 8 to train", "2026-11-26 08:00"),
    ("remind me tomorrow to buy sun cream", "2026-11-26 09:00"),
    ("remind me tomorrow at 9 to send the fri results", "2026-11-26 09:00"),
    ("remind me tomorrow at 10 about the friday meeting", "2026-11-26 10:00"),
])
def test_one_off_times(sentence, at):
    got = parse(sentence, NOW)
    assert got.get("at") == at and "days" not in got and "time" not in got, got


@pytest.mark.parametrize("sentence, time, days", [
    ("every evening at 8 remind me to take my pill", "20:00", None),
    ("every night at 11 back up the project", "23:00", None),
    ("every day at 8 check the news", "08:00", None),
    ("on friday evening at 7 remind me to train", "19:00", [5]),
    ("every sunday at 10 remind me to call mum", "10:00", [7]),
    ("fri at 9 call mum", "09:00", [5]),
    ("mon and fri at 9 check my email", "09:00", [1, 5]),
    ("buy sun cream on fridays at 10", "10:00", [5]),
])
def test_repeating_times(sentence, time, days):
    got = parse(sentence, NOW)
    assert got.get("time") == time and got.get("days") == days and "at" not in got, got
