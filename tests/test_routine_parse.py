from datetime import datetime

import pytest

from core.routine_parse import parse

NOW = datetime(2026, 11, 25, 20, 0)


@pytest.mark.parametrize("sentence, expect", [
    ("Remind me to call mum at 5pm", {"kind": "say", "text": "Reminder: Call mum.", "at": "2026-11-26 17:00"}),
    ("remind me in 20 minutes to check the oven", {"kind": "say", "at": "2026-11-25 20:20"}),
    ("every weekday at 8:30 give me the news", {"kind": "prompt", "time": "08:30", "days": [1, 2, 3, 4, 5]}),
    ("on mondays and fridays at 9 check my email", {"text": "Check my email", "time": "09:00", "days": [1, 5]}),
    ("every 30 minutes between 9 and 17 remind me to drink water",
     {"kind": "say", "every_minutes": 30, "between": "09:00-17:00"}),
    ("tomorrow morning remind me to submit the report", {"at": "2026-11-26 08:00"}),
    ("on the 1st of every month at 10 remind me to pay rent", {"monthly_day": 1, "time": "10:00"}),
    ("when you start tell me the weather", {"kind": "prompt", "on": "startup", "text": "Tell me the weather"}),
    ("every day at 7am research hackathon news in the background",
     {"kind": "task", "time": "07:00", "text": "Research hackathon news"}),
    ("Jarvis, set a reminder to stretch every hour", {"kind": "say", "every_minutes": 60}),
    ("every evening summarise my day", {"time": "19:00", "text": "Summarise my day"}),
    ("at weekends at 10 remind me to water plants", {"days": [6, 7], "time": "10:00"}),
])
def test_sentences(sentence, expect):
    got = parse(sentence, NOW)
    assert got["when"]
    for k, v in expect.items():
        assert got[k] == v, (k, got)


def test_no_time_is_reported():
    got = parse("remind me to buy milk", NOW)
    assert not got["when"] and got["text"] == "Reminder: Buy milk."


def test_result_feeds_the_rules():
    from core.routines import rules as R
    for s in ("every weekday at 8:30 check mail", "every 15 minutes stretch", "on the 31st of every month at 9 pay"):
        args = parse(s, NOW)
        assert R.rule_from_args(args, None)["type"] in ("weekly", "interval", "monthly")
