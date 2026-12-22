from datetime import datetime

import pytest

from assistant.core.timeparse import (
    next_on_days,
    parse_when,
    repeat_phrase,
    split_reminder,
    split_repeat,
)


def d(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute)          # October 2026; "now" is the 29th, 15:30


@pytest.mark.parametrize("text, expected", [
    ("in 20 minutes", d(29, 15, 50)),
    ("in 2 hours", d(29, 17, 30)),
    ("in an hour and a half", d(29, 17)),
    ("at 5 pm", d(29, 17)),
    ("at 5 p m", d(29, 17)),
    ("at 5:30 p m", d(29, 17, 30)),
    ("at five thirty pm", d(29, 17, 30)),
    ("at 5", d(29, 17)),                       # no am/pm: the next time that hour comes round
    ("at 9", d(29, 21)),
    ("at 3", d(30, 3)),                       # known quirk: 3:00 PM has passed, so 3 AM tomorrow
    ("at 13", d(30, 13)),
    ("at 12 am", d(30, 0)),
    ("at 12 pm", d(30, 12)),
    ("at noon", d(30, 12)),                   # noon today has passed
    ("tomorrow at nine", d(30, 9)),
    ("tomorrow at 5", d(30, 17)),             # daytime hours 1-6 mean PM when a day is given
    ("tomorrow at 5:30 am", d(30, 5, 30)),
    ("tomorrow at midnight", d(30, 0)),
    ("today at 9 am", d(29, 9)),              # in the past on purpose: the tool says so
])
def test_parse_when(now, text, expected):
    assert parse_when(text, now) == expected


@pytest.mark.parametrize("text", [
    "", "in", "at", "tomorrow", "at 25", "at 5:75", "next friday", "in a bit",
    "in 0 minutes", "in 3 days", "at the store",
])
def test_parse_when_rejects_non_times(now, text):
    assert parse_when(text, now) is None


@pytest.mark.parametrize("text, expected", [
    ("check the oven in twenty minutes", ("check the oven", "in twenty minutes")),
    ("call mom tomorrow at 9", ("call mom", "tomorrow at 9")),
    ("look at the stars at 9 pm", ("look at the stars", "at 9 pm")),
    ("sign in at 5", ("sign in", "at 5")),
    ("call mom by tomorrow at nine", ("call mom", "tomorrow at nine")),
    ("in twenty minutes to check the oven", ("check the oven", "in twenty minutes")),
    ("buy milk", ("buy milk", "")),
    ("in twenty minutes", ("", "in twenty minutes")),
])
def test_split_reminder(now, text, expected):
    assert split_reminder(text, now) == expected

@pytest.mark.parametrize("text, days, rest", [
    ("7 am every weekday", (0, 1, 2, 3, 4), "7 am"),
    ("every weekday at 7 am", (0, 1, 2, 3, 4), "at 7 am"),
    ("7 am daily", tuple(range(7)), "7 am"),
    ("7 am every day", tuple(range(7)), "7 am"),
    ("at 7 am on weekdays", (0, 1, 2, 3, 4), "at 7 am"),
    ("8 am every weekend", (5, 6), "8 am"),
    ("7 am every monday", (0,), "7 am"),
    ("7 am on mondays", (0,), "7 am"),
    ("7 am every monday and thursday", (0, 3), "7 am"),
    ("7 am every monday wednesday and friday", (0, 2, 4), "7 am"),
    ("7 am on monday", (), "7 am on monday"),       # one named day is NOT a repeat
    ("7 am every other day", (), "7 am every other day"),
    ("7 am", (), "7 am"),
    ("", (), ""),
])
def test_split_repeat(text, days, rest):
    assert split_repeat(text) == (days, rest)


@pytest.mark.parametrize("days, spoken", [
    (tuple(range(7)), "every day"), ((0, 1, 2, 3, 4), "every weekday"), ((5, 6), "every weekend"),
    ((0,), "every Monday"), ((0, 3), "every Monday and Thursday"),
    ((0, 2, 4), "every Monday, Wednesday and Friday"),
])
def test_repeat_phrase_and_the_round_trip(days, spoken):
    assert repeat_phrase(days) == spoken
    assert split_repeat(spoken) == (days, "")


@pytest.mark.parametrize("hour, minute, days, expected", [
    (7, 0, (0, 1, 2, 3, 4), datetime(2026, 10, 30, 7)),      # Thursday 3:30 PM: 7 AM is gone, so Friday
    (17, 0, (0, 1, 2, 3, 4), datetime(2026, 10, 29, 17)),    # 5 PM is still ahead today
    (7, 0, (5, 6), datetime(2026, 10, 31, 7)),               # weekends: Saturday
    (7, 0, (0,), datetime(2026, 11, 2, 7)),                  # Mondays
    (7, 0, (3,), datetime(2026, 11, 5, 7)),                  # Thursdays: a week from today
    (15, 30, (3,), datetime(2026, 11, 5, 15, 30)),           # strictly later than now, so not 3:30 today
])
def test_next_on_days(now, hour, minute, days, expected):
    assert next_on_days(hour, minute, days, now) == expected
