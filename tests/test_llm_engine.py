import json

import pytest
from fakes import FakeBackend

from assistant.core.llm_engine import (
    _EVIDENCE,
    INTENT_SLOTS,
    ROUTE_SCHEMA,
    ROUTER,
    LLMEngine,
    parse_route,
)
from assistant.interfaces import Intent
from assistant.llm.base import LLMError


def route(intent: str, argument: str = "") -> str:
    return json.dumps({"intent": intent, "argument": argument})


@pytest.mark.parametrize("raw, expected", [
    ('{"intent":"set_timer","argument":"5 minutes"}', ("set_timer", "5 minutes")),
    ('{"intent":"chat"}', ("chat", "")),
    ('{"intent":"volume_up","argument":null}', ("volume_up", "")),
    ('{"intent":"greet","argument":""}', None),              # not one of our intents
    ("not json", None),
    ("[1, 2]", None),
    ('{\n  "intent": "chat",\n  "argument": "Once upon a time, in a land far', ("chat", "")),
    ('{"intent": "tell_joke", "argument": "ow', ("tell_joke", "")),
    ('{"intent": "set_timer", "argument": "5 minu', None),   # truncated, and the argument matters
])
def test_parse_route(raw, expected):
    assert parse_route(raw) == expected


def test_slots_come_from_one_table():
    assert set(INTENT_SLOTS) <= set(_EVIDENCE)
    assert ROUTE_SCHEMA["properties"]["intent"]["enum"] == [*INTENT_SLOTS, "chat"]
    for name in INTENT_SLOTS:
        assert name in ROUTER.content, f"the router prompt never mentions {name}"


def test_tool_intents_carry_their_slot():
    engine = LLMEngine(FakeBackend(route("set_timer", "5 minutes")))
    assert engine.parse("wake me in five minutes") == Intent(
        "set_timer", {"duration": "5 minutes"}, confidence=0.7)


def test_arguments_are_dropped_for_intents_without_a_slot():
    engine = LLMEngine(FakeBackend(route("volume_up", "10% louder")))
    assert engine.parse("it's too quiet in here") == Intent("volume_up", {}, confidence=0.7)


def test_chat_becomes_a_chat_reply_intent():
    engine = LLMEngine(FakeBackend(route("chat"), answer="Paris."))
    assert engine.parse("capital of France") == Intent("chat_reply", {"text": "Paris."}, 0.7)


def test_truncated_router_output_still_chats():
    backend = FakeBackend(route='{"intent": "chat", "argument": "Once upon a time', answer="A story.")
    assert LLMEngine(backend).parse("tell me a story").slots == {"text": "A story."}


@pytest.mark.parametrize("backend", [
    FakeBackend(route=route("greet")),                       # hallucinated tool
    FakeBackend(route="garbage"),
    FakeBackend(error=LLMError("down")),
    FakeBackend(route=route("chat"), answer=""),
])
def test_anything_unusable_is_not_understood(backend):
    assert LLMEngine(backend).parse("hello") is None


def test_blank_input_never_calls_the_model():
    backend = FakeBackend()
    assert LLMEngine(backend).parse("   ") is None and backend.calls == []


@pytest.mark.parametrize("proposed, text, accepted", [
    ("get_time", "what time is it", True),
    ("get_time", "do you know what time it is", True),
    ("get_time", "tell me the current time", True),
    ("get_time", "what's the time right now", True),
    ("get_time", "what's the capital of France", False),
    ("get_time", "what time do banks open today", False),
    ("get_time", "what time does the library open", False),
    ("get_time", "what time does the sun set in London", False),
    ("get_weather", "how's the weather in Delhi", True),
    ("get_weather", "do I need an umbrella today", True),
    ("get_weather", "what's the capital of Italy", False),
    ("web_search", "google the latest python release", True),
    ("web_search", "who invented the telephone", False),
    ("calculate", "what's seven plus nine", True),
    ("calculate", "tell me a story", False),
    ("tell_joke", "do you know any good puns", True),
    ("tell_joke", "tell me a fun fact", False),
    ("volume_up", "I can barely hear the music", True),
    ("volume_up", "what's up", False),
    ("set_alarm", "wake me up at seven", True),
    ("set_alarm", "tell me a story", False),
    ("cancel_alarm", "turn off my alarm", True),
    ("list_alarms", "what time is it", False),
    ("system_status", "how much battery is left", True),
    ("system_status", "how full is my hard drive", True),
    ("system_status", "what's the capital of France", False),
    ("play_music", "put the tunes back on", True),
    ("play_music", "what's the capital of France", False),
    ("pause_music", "hold the music for a second", True),
    ("pause_music", "tell me a fun fact", False),
    ("next_track", "I don't like this song", True),
    ("next_track", "hello there", False),
    ("previous_track", "play that song again", True),
    ("previous_track", "what's the weather", False),
    ("now_playing", "who is singing this", True),
    ("now_playing", "who wrote Hamlet", False),
    ("get_calendar", "am I busy tomorrow", True),
    ("get_calendar", "tell me a story", False),
    ("list_timers", "how much time left on my timer", True),
    ("list_timers", "what is the capital of France", False),
    ("cancel_timer", "stop the countdown", True),
    ("cancel_timer", "hello there", False),
    ("mute_volume", "silence the speakers", True),
    ("mute_volume", "tell me a story", False),
])
def test_evidence_gate(proposed, text, accepted):
    """A tool intent is only believed if the request contains words that make it plausible;
    otherwise the request is answered as chat instead."""
    parsed = LLMEngine(FakeBackend(route(proposed, "x"), answer="chat answer")).parse(text)
    assert parsed.name == (proposed if accepted else "chat_reply")


def test_chat_history_is_used_bounded_and_resettable():
    backend = FakeBackend(route=route("chat"), answer="ok")
    engine = LLMEngine(backend, history_turns=1)

    def chat_messages():
        return [messages for messages, schema in backend.calls if schema is None]

    engine.parse("first")
    engine.parse("second")
    assert len(chat_messages()[0]) == 2                      # system + user
    assert len(chat_messages()[1]) == 4                      # system + first exchange + user
    engine.parse("third")
    assert len(chat_messages()[2]) == 4                      # history_turns=1 keeps only one exchange
    engine.reset()
    engine.parse("fourth")
    assert len(chat_messages()[3]) == 2
