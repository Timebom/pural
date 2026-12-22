from datetime import datetime

import pytest

from assistant.core.dispatcher import Dispatcher
from assistant.interfaces import Intent, ToolResult
from assistant.tools import chat, clock, fun
from assistant.tools.calculator import calculate


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment


@pytest.mark.parametrize("hour, minute, spoken", [
    (0, 5, "12:05 AM"), (9, 0, "9:00 AM"), (12, 0, "12:00 PM"),
    (15, 7, "3:07 PM"), (23, 59, "11:59 PM"),
])
def test_get_time_uses_a_12_hour_clock(monkeypatch, hour, minute, spoken):
    monkeypatch.setattr(clock, "datetime", FixedClock(datetime(2026, 10, 29, hour, minute)))
    assert clock.get_time({}).message == f"It's {spoken}."


def test_get_date(monkeypatch):
    monkeypatch.setattr(clock, "datetime", FixedClock(datetime(2026, 10, 29, 9, 0)))
    assert clock.get_date({}).message == "Today is Thursday, October 29, 2026."


def test_jokes_never_repeat_back_to_back():
    previous = None
    for _ in range(100):
        joke = fun.tell_joke({}).message
        assert joke in fun._JOKES and joke != previous
        previous = joke


def test_chat_reply():
    assert chat.chat_reply({"text": "  Paris. "}) == ToolResult(True, "Paris.")
    assert not chat.chat_reply({}).ok


@pytest.mark.parametrize("expression, message", [
    ("12 times 3", "The answer is 36."),
    ("7 divided by 2", "The answer is 3.5."),
    ("1 divided by 3", "The answer is 0.333333."),
    ("100 divided by 5", "The answer is 20."),
    ("2 plus 2", "The answer is 4."),
    ("2 minus 2", "The answer is 0."),
    ("2 x 3", "The answer is 6."),
    ("2 to the power of 10", "The answer is 1024."),
    ("seven plus nine", "The answer is 16."),
    ("twelve times twelve", "The answer is 144."),
    ("fifty minus fourteen", "The answer is 36."),
    ("-5 plus 3", "The answer is -2."),
])
def test_calculator_answers(expression, message):
    result = calculate({"expression": expression})
    assert result.ok and result.message == message


@pytest.mark.parametrize("expression, message", [
    ("5 divided by 0", "I can't divide by zero."),
    ("9 to the power of 999", "Sorry, I couldn't work that out."),
    ("hello", "Sorry, I couldn't work that out."),
    ("", "Sorry, I couldn't work that out."),
    ("__import__('os').system('echo hi')", "Sorry, I couldn't work that out."),
    ("what's the battery life of the iphone 17", "Sorry, I couldn't work that out."),
])
def test_calculator_refuses_safely(expression, message):
    result = calculate({"expression": expression})
    assert not result.ok and result.message == message


def test_dispatcher_unknown_intent():
    result = Dispatcher().run(Intent("nope"))
    assert not result.ok and result.message == "I can't do that yet."


def test_dispatcher_survives_a_crashing_tool():
    d = Dispatcher()

    def boom(slots):
        raise RuntimeError("bug")

    d.register("boom", boom)
    result = d.run(Intent("boom"))
    assert not result.ok and "went wrong" in result.message


def test_dispatcher_passes_slots():
    d = Dispatcher()
    d.register("echo", lambda slots: ToolResult(True, slots["x"]))
    assert d.run(Intent("echo", {"x": "hi"})).message == "hi"
