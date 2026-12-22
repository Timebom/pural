import pytest

from assistant.core.intents import normalize
from assistant.core.parsing import parse_duration, parse_number, words_to_digits


@pytest.mark.parametrize("raw, expected", [
    ("Hey Assistant, set a timer for 5 minutes, please.", "set a timer for 5 minutes"),
    ("What’s 2+2?", "what's 2+2"),
    ("Wake me at 5:30 tomorrow.", "wake me at 5:30 tomorrow"),
    ("Wake me at 5:30 p.m.", "wake me at 5:30 p m"),
    ("Set a five-minute timer", "set a five minute timer"),
    ("  What   time is it?? ", "what time is it"),
    ("Volume to 2.5", "volume to 2.5"),
    ("Okay assistant what time is it", "what time is it"),
    ("please turn it up", "turn it up"),
    ("", ""),
    ("?!", ""),
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize("text, seconds", [
    ("5 minutes", 300), ("five minutes", 300), ("10 minute", 600), ("an hour", 3600),
    ("half an hour", 1800), ("a half hour", 1800), ("two and a half hours", 9000),
    ("one and a half minutes", 90), ("an hour and a half", 5400),
    ("a minute and a half", 90), ("1 hour 30 minutes", 5400),
    ("twenty five seconds", 25), ("forty-five seconds", 45), ("2.5 hours", 9000),
    ("five", None), ("soon", None), ("0 minutes", None), ("", None),
])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "   ", "minutes minutes", "a", "and", "half",
                                  "nan minutes", "inf hours"])
def test_parse_duration_never_raises(text):
    result = parse_duration(text)
    assert result is None or (isinstance(result, int) and result > 0)


@pytest.mark.parametrize("text, number", [
    ("40", 40), ("forty", 40), ("forty five", 45), ("twenty-five", 25),
    ("fifty percent", 50), ("40%", 40), ("a hundred", 100), ("one hundred", 100),
    ("hundred", 100), ("five", 5), ("zero", 0), ("the volume to twenty", 20),
    ("twenty twenty", 20), ("one hundred and five", 105), ("two hundred forty five", 245),
    ("two hundred", 200), ("a hundred and that", 100), ("ten five", 10),
    ("max", None), ("", None),
])
def test_parse_number(text, number):
    assert parse_number(text) == number


@pytest.mark.parametrize("text, expected", [
    ("seven plus nine", "7 plus 9"), ("forty-five minus ten", "45 minus 10"),
    ("-5 + 3", "-5 + 3"), ("10-3", "10-3"), ("2.5 times 4", "2.5 times 4"),
    ("one hundred and five plus two", "105 plus 2"),
    ("two hundred forty five divided by five", "245 divided by 5"),
    ("a hundred times two", "100 times 2"), ("twelve times twelve", "12 times 12"),
    ("", ""),
])
def test_words_to_digits(text, expected):
    assert words_to_digits(text) == expected
