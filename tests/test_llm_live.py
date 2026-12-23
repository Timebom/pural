import os

import pytest

from assistant.core.llm_engine import LLMEngine
from assistant.core.parsing import parse_duration
from assistant.llm.lmstudio_backend import LMStudioBackend
from assistant.llm.ollama_backend import OllamaBackend

pytestmark = pytest.mark.live

# Cases already used to tune the prompt, plus the latest blind set.
# Workflow: write the NEXT blind set in FRESH. When it has been used to tune, move it to SEEN.
SEEN = [
    ("wake me up in five minutes", "set_timer"), ("can you start a countdown for ten minutes", "set_timer"),
    ("do you know what time it is", "get_time"), ("which day of the week is it", "get_date"),
    ("it's too quiet in here", "volume_up"), ("that's way too loud", "volume_down"),
    ("I can't hear anything", "volume_up"), ("put the volume at sixty", "set_volume"),
    ("what do you get if you multiply seven by eight", "calculate"),
    ("tell me something that will make me laugh", "tell_joke"),
    ("hello there", "chat_reply"), ("who wrote Hamlet", "chat_reply"),
    ("tell me a fun fact about owls", "chat_reply"), ("what's a fun fact about the moon", "chat_reply"),
    ("how are you doing today", "chat_reply"), ("what's the weather like", "get_weather"),
    ("tell me a story about a dragon", "chat_reply"), ("what's the capital of France", "chat_reply"),
    ("set a timer for forty-five seconds", "set_timer"), ("start a two hour timer", "set_timer"),
    ("remind me in three hours", "set_timer"), ("turn the volume all the way up", "volume_up"),
    ("set the volume to 50 percent", "set_volume"), ("make volume a bit softer", "volume_down"),
    ("what is twelve times twelve", "calculate"), ("compute fifty minus fourteen", "calculate"),
    ("how much is 100 divided by 5", "calculate"), ("tell me the current time", "get_time"),
    ("what's today's date", "get_date"), ("what year is it", "get_date"),
    ("tell me a funny joke", "tell_joke"), ("do you know any good puns", "tell_joke"),
    ("what time do banks open today", "chat_reply"), ("how many days in a leap year", "chat_reply"),
    ("can you tell me a scary story", "chat_reply"),
    ("who is the president of the United States", "chat_reply"),
    ("how's the weather in Delhi", "get_weather"), ("will it rain tomorrow", "get_weather"),
    ("do I need an umbrella today", "get_weather"),
    ("look up the history of the telephone online", "web_search"),
    ("google the latest python release", "web_search"),
    ("who invented the telephone", "chat_reply"), ("why is the sky blue", "chat_reply"),
    ("what time does the library open", "chat_reply"),
    ("what day does the store close", "chat_reply"),
    ("get me up at six thirty tomorrow", "set_alarm"),
    ("I need an alarm for seven in the morning", "set_alarm"),
    ("wake me every weekday at six forty five", "set_alarm"),
    ("which alarms are active", "list_alarms"),
    ("cancel the alarm I set for nine", "cancel_alarm"),
    ("how much battery is left", "system_status"),
    ("how full is my hard drive", "system_status"),
    ("what's using all my memory", "system_status"),
    ("what's the battery life of the new Galaxy", "chat_reply"),
    ("how much storage does a PlayStation 5 have", "chat_reply"),
    ("how much memory does the human brain have", "chat_reply"),
    ("what's a good alarm clock to buy", "chat_reply"),
    ("shut the computer down for me", "chat_reply"),
]
FRESH = [
    ("put the music back on", "play_music"),
    ("hold the tunes for a moment", "pause_music"),
    ("I'm not feeling this track, skip it", "next_track"),
    ("go back and replay the previous song", "previous_track"),
    ("who is singing this track right now", "now_playing"),
    ("am I free tomorrow afternoon", "get_calendar"),
    ("what meetings do I have lined up this week", "get_calendar"),
    ("when is my next appointment", "get_calendar"),
    ("who invented the Gregorian calendar", "chat_reply"),
    ("what's playing at the movie theater tonight", "chat_reply"),
]

BACKEND = os.environ.get("VA_LIVE_BACKEND", "ollama")
MODELS = os.environ.get("VA_LIVE_MODELS", "" if BACKEND == "lmstudio" else "llama3.2").split(",")


@pytest.mark.parametrize("model", MODELS)
def test_router_scoreboard(model):
    if BACKEND == "lmstudio":
        host = os.environ.get("VA_LIVE_HOST", "http://localhost:1234")
        backend = LMStudioBackend(model, host=host, temperature=0, max_tokens=150)
    else:
        backend = OllamaBackend(model, temperature=0, max_tokens=150)
    problem = backend.check()
    if problem:
        pytest.skip(problem)
    engine = LLMEngine(backend)
    failures = []
    for text, want in SEEN + FRESH:
        engine.reset()                                # no chat history leaking between cases
        intent = engine.parse(text)
        got = intent.name if intent else None
        ok = got == want
        if ok and got == "set_timer":                 # a label is not enough: the timer must work
            ok = parse_duration(intent.slots.get("duration", "")) is not None
        if not ok:
            failures.append(f"  {text!r}: wanted {want}, got {got} {intent.slots if intent else ''}")
    total = len(SEEN) + len(FRESH)
    assert len(failures) <= total * 0.1, \
        f"{model}: {total - len(failures)}/{total}\n" + "\n".join(failures)
