import json
import logging
import re
from collections import deque
from collections.abc import Callable
from datetime import datetime

from assistant.core.intents import normalize
from assistant.core.parsing import NUMBER_WORDS
from assistant.interfaces import Intent
from assistant.llm.base import LLMBackend, LLMError, Message

log = logging.getLogger(__name__)

# intent -> name of its single slot (None = takes no slot). One source of truth:
# the schema's enum and the arguments -> slot mapping both come from this dict.
INTENT_SLOTS: dict[str, str | None] = {
    "set_timer": "duration",
    "list_timers": None,
    "cancel_timer": "which",
    "get_time": None,
    "get_date": None,
    "set_volume": "level",
    "volume_up": None,
    "volume_down": None,
    "mute_volume": None,
    "calculate": "expression",
    "tell_joke": None,
    "get_weather": "location",
    "web_search": "query",
    "set_alarm": "when",
    "list_alarms": None,
    "cancel_alarm": "which",
    "system_status": "what",
    "play_music": None,
    "pause_music": None,
    "next_track": None,
    "previous_track": None,
    "now_playing": None,
    "get_calendar": "when",
    "open_app": "app",
    "define_word": "word",
    "take_note": "text",
    "list_notes": None,
    "delete_note": "query",
    "find_files": "query",
    "open_folder": "folder",
    "read_clipboard": None,
    "copy_text": "text",
    "clear_clipboard": None,
    "clipboard_action": "action",
}
CHAT = "chat"

ROUTE_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": [*INTENT_SLOTS, CHAT]},
        "argument": {"type": "string"},
    },
    "required": ["intent", "argument"],
}

ROUTER = Message("system", """You route requests for a voice assistant. Reply with JSON: an intent and an argument.

Intents:
- set_timer: start a countdown for a DURATION, or remind me after some time. argument = the duration, e.g. "5 minutes".
- list_timers: the user asks which timers are active or how much time is left on a timer.
- cancel_timer: cancel or stop an active timer. argument = which duration or "all"; empty if not said.
- set_alarm: set an alarm or wake-up call for a CLOCK TIME. argument = the time, plus any repeat, e.g. "7 am" or "6:30 every weekday".
- list_alarms: the user asks which alarms are set.
- cancel_alarm: cancel, delete or turn off an alarm. argument = which one, e.g. "7 am" or "all"; empty if not said.
- system_status: the user asks about THIS computer's battery, cpu, memory or disk. argument = battery, cpu, memory or disk; empty for a general check.
- get_time: the user asks what time it is.
- get_date: the user asks for today's date, the day of the week, or the year.
- set_volume: set the volume to a specific level. argument = the level, e.g. "40".
- volume_up: the user wants more volume: louder, turn it up, too quiet, too soft, can't hear.
- volume_down: the user wants less volume: quieter, turn it down, too loud.
- mute_volume: mute or silence the computer's audio.
- calculate: do arithmetic. argument = the expression, e.g. "12 times 3".
- tell_joke: ONLY when the user asks for a joke or something to make them laugh.
- get_weather: the user asks about the weather or a forecast. argument = the place and/or "tomorrow" if mentioned, else empty.
- web_search: ONLY when the user explicitly asks to search, google or look something up online. argument = what to search for.
- play_music: start or resume music playback in the currently open player.
- pause_music: pause or stop music playback.
- next_track: skip to the next song or track.
- previous_track: go back to the previous song or track.
- now_playing: the user asks what song, track or artist is currently playing.
- get_calendar: the user asks about events, meetings, appointments or their schedule on their calendar. argument = "today", "tomorrow", "this week", "next week", a weekday, a date, or "next" for the next event; empty for today.
- open_app: open or launch an installed desktop application. argument = the app name, e.g. "Spotify" or "Firefox"; empty if not named.
- define_word: look up the dictionary definition, pronunciation, synonyms or meaning of a word. argument = the word, e.g. "love" or "ephemeral".
- take_note: save a quick local note. argument = the note text; empty if not given.
- list_notes: list or read the user's saved notes.
- delete_note: delete or clear a saved note. argument = which note, "last", or "all"; empty if not said.
- find_files: find a local file or folder on this computer (Documents, Downloads, Desktop, etc.). argument = filename, keywords, and/or file type like "resume pdf" or "budget".
- open_folder: open a local folder such as Downloads, Documents, Desktop, Pictures, or a named folder. argument = the folder name.
- read_clipboard: read or show what is currently copied on the user's clipboard.
- copy_text: copy a given text onto the user's clipboard. argument = the exact text to copy; empty if not provided.
- clear_clipboard: clear or empty the user's clipboard.
- clipboard_action: do something with the current clipboard text (summarize, explain, rewrite, fix grammar, translate, bullet points, or save as note). argument = the action, e.g. "summarize", "explain", "rewrite", "save_note", or "translate to Spanish".
- chat: everything else, including questions, facts, trivia, stories, advice, greetings and small talk.

Rules:
- A question about facts, people, places, science, trivia or advice is ALWAYS chat, even if it starts with "what's the".
- The argument is a short phrase copied from the request, or empty. For chat it is ALWAYS empty.
- For set_timer the argument must include the unit: seconds, minutes or hours.
- The battery, storage or memory of any other thing (a phone, a game console, the human brain) is a chat question.

Examples:
"what's the weather in Paris" -> {"intent": "get_weather", "argument": "Paris"}
"is it going to rain tomorrow" -> {"intent": "get_weather", "argument": "tomorrow"}
"search the web for the best pizza recipe" -> {"intent": "web_search", "argument": "the best pizza recipe"}
"what's the capital of Italy" -> {"intent": "chat", "argument": ""}
"what's the population of India" -> {"intent": "chat", "argument": ""}
"what's the tallest mountain" -> {"intent": "chat", "argument": ""}
"give me an interesting fact about whales" -> {"intent": "chat", "argument": ""}
"tell me a story about a pirate" -> {"intent": "chat", "argument": ""}
"what year is it" -> {"intent": "get_date", "argument": ""}
"I can't hear you" -> {"intent": "volume_up", "argument": ""}
"it's hurting my ears" -> {"intent": "volume_down", "argument": ""}
"remind me in half an hour" -> {"intent": "set_timer", "argument": "half an hour"}
"set a timer for forty five seconds" -> {"intent": "set_timer", "argument": "forty five seconds"}
"what's two hundred divided by four" -> {"intent": "calculate", "argument": "two hundred divided by four"}
"what's eleven plus nine" -> {"intent": "calculate", "argument": "eleven plus nine"}
"set the volume to forty" -> {"intent": "set_volume", "argument": "forty"}
"put the volume at forty five" -> {"intent": "set_volume", "argument": "forty five"}
"wake me up at seven in the morning" -> {"intent": "set_alarm", "argument": "7 am"}
"set an alarm for six thirty every weekday" -> {"intent": "set_alarm", "argument": "6:30 every weekday"}
"what alarms do I have" -> {"intent": "list_alarms", "argument": ""}
"turn off my 7 am alarm" -> {"intent": "cancel_alarm", "argument": "7 am"}
"how much battery do I have left" -> {"intent": "system_status", "argument": "battery"}
"is my computer running slow" -> {"intent": "system_status", "argument": "cpu"}
"how much storage does the iPhone 17 have" -> {"intent": "chat", "argument": ""}
"what's my phone battery at" -> {"intent": "chat", "argument": ""}
"put the tunes back on" -> {"intent": "play_music", "argument": ""}
"hold the music" -> {"intent": "pause_music", "argument": ""}
"I don't like this song" -> {"intent": "next_track", "argument": ""}
"play the previous track again" -> {"intent": "previous_track", "argument": ""}
"what's the name of this track" -> {"intent": "now_playing", "argument": ""}
"am I busy tomorrow" -> {"intent": "get_calendar", "argument": "tomorrow"}
"when is my next appointment" -> {"intent": "get_calendar", "argument": "next"}
"fire up spotify" -> {"intent": "open_app", "argument": "Spotify"}
"can you open visual studio code" -> {"intent": "open_app", "argument": "Visual Studio Code"}
"what is love" -> {"intent": "define_word", "argument": "love"}
"define serendipity" -> {"intent": "define_word", "argument": "serendipity"}
"jot down buy oat milk" -> {"intent": "take_note", "argument": "buy oat milk"}
"show my saved notes" -> {"intent": "list_notes", "argument": ""}
"delete my last note" -> {"intent": "delete_note", "argument": "last"}
"find my resume pdf" -> {"intent": "find_files", "argument": "resume pdf"}
"open my downloads folder" -> {"intent": "open_folder", "argument": "downloads"}
"what did I just copy" -> {"intent": "read_clipboard", "argument": ""}
"copy hello world to my clipboard" -> {"intent": "copy_text", "argument": "hello world"}
"clear my clipboard" -> {"intent": "clear_clipboard", "argument": ""}
"summarize my clipboard" -> {"intent": "clipboard_action", "argument": "summarize"}
"save my clipboard as a note" -> {"intent": "clipboard_action", "argument": "save_note"}
"""
)

_CHAT_RULES = (
    "You are a friendly voice assistant. Answer in one or two short sentences, "
    "in plain spoken language with no lists, markdown or emoji. You cannot check "
    "live information such as weather or news; say so briefly if asked."
    "You cannot perform actions yourself, so never claim to have done something."
)


def _chat_system() -> Message:
    now = datetime.now()
    return Message("system", f"{_CHAT_RULES} Today's date is {now:%A, %B %d, %Y}. "
        "You can tell stories, jokes and fun facts.")


# Words that must appear in the request before a tool intent is believed.
_NUMBERS = "|".join(sorted(NUMBER_WORDS))
_VOLUME_TOPIC = (r"volume|sound|loud\w*|quiet\w*|soft\w*|hear\w*|noise|noisy|music|ears?"
                 r"|mute|raise|lower|boost")
_EVIDENCE = {
    "set_timer": r"timer|countdown|alarm|remind\w*|wake|seconds?|minutes?|hours?",
    "list_timers": r"timer\w*|countdown|time\s+left|remaining",
    "cancel_timer": r"timer\w*|countdown",
    "get_time": r"the\s+time|time\s+(?:is\s+it|it\s+is|now)|clock|current\s+time",
    "get_date": r"date|day|today|month|year|week",
    "set_volume": _VOLUME_TOPIC + r"|level", # |\b(?:to|at)\b
    "volume_up": _VOLUME_TOPIC,
    "volume_down": _VOLUME_TOPIC,
    "mute_volume": _VOLUME_TOPIC + r"|silenc\w*|unmute",
    "calculate": rf"\d+|{_NUMBERS}|plus|minus|times|divid\w*|multipl\w*|percent|squared|over",
    "tell_joke": r"jok\w*|laugh\w*|funny|puns?|humou?r",
    "get_weather": r"weather|forecast|rain\w*|snow\w*|temperature|sunny|cloudy|windy|umbrella|humid\w*|hot|cold",
    "web_search": r"search\w*|google|look|find|web|internet|online",
    "set_alarm": r"alarm\w*|wake|get me up|ring me",
    "list_alarms": r"alarm\w*",
    "cancel_alarm": r"alarm\w*",
    "system_status": r"battery|cpu|processor|memory|ram|disk|drive|storage|space|computer|laptop|mac|system|charg\w*|slow|full",
    "play_music": r"play\w*|resume|unpause|music|song|track|tunes?|audio|playback",
    "pause_music": r"pause\w*|stop|halt|hold|music|song|track|tunes?|audio|playback",
    "next_track": r"next|skip|forward|song|track|music|different",
    "previous_track": r"previous|prev|last|back|again|replay|song|track|music",
    "now_playing": r"playing|song|track|artist|sing\w*|music|listening",
    "get_calendar": r"calendar|schedule|agenda|events?|meetings?|appointments?|busy|plans?|free|next",
    "open_app": r"open|launch|start|run|fire\s+up|bring\s+up|app\w*",
    "define_word": r"defin\w*|meaning|mean|dictionary|synonym\w*|antonym\w*|word|what\s+is",
    "take_note": r"note\w*|jot|write\s+down|memo",
    "list_notes": r"note\w*|memo\w*",
    "delete_note": r"note\w*|memo\w*",
    "find_files": r"find|locate|search|file\w*|folder\w*|directory|pdf|doc\w*|xls\w*|csv|png|jpg|zip|document\w*",
    "open_folder": r"open|show|folder|directory|downloads?|documents?|desktop|pictures|photos|videos|home",
    "read_clipboard": r"clipboard|cop(?:y|ied)|paste",
    "copy_text": r"copy|clipboard",
    "clear_clipboard": r"clear|empty|wipe|erase|clipboard",
    "clipboard_action": r"clipboard|cop(?:y|ied)",
}
_EVIDENCE = {k: re.compile(rf"\b(?:{v})\b") for k, v in _EVIDENCE.items()}

_INTENT_FIELD = re.compile(r'"intent"\s*:\s*"(\w+)"')


def parse_route(raw: str) -> tuple[str, str] | None:
    """Validate the router's JSON. Returns (intent, argument), or None if unusable."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Truncated output (a runaway argument hit max_tokens). `intent` comes first,
        # so it may still be readable. Trust it only when no argument is needed.
        match = _INTENT_FIELD.search(raw)
        if match:
            name = match.group(1)
            if name == CHAT or (name in INTENT_SLOTS and INTENT_SLOTS[name] is None):
                return name, ""
        return None
    if not isinstance(data, dict):
        return None
    intent = data.get("intent")
    if intent != CHAT and intent not in INTENT_SLOTS:
        return None
    argument = data.get("argument", "")
    return intent, argument.strip() if isinstance(argument, str) else ""


def _to_intent(intent: str, argument: str) -> Intent:
    slot = INTENT_SLOTS[intent]
    slots = {slot: argument} if slot and argument else {} # junk args on no-slot intents are dropped
    return Intent(intent, slots, confidence=0.7) # rules say 1.0; the LLM is less sure


class LLMEngine:
    """Statisfies IntentEngine. Routes with one constrained call; chats with a seconds,"""

    def __init__(self, backend: LLMBackend, history_turns: int = 4) -> None:
        self._backend = backend
        self._history: deque[Message] = deque(maxlen=2 * history_turns)

    def reset(self) -> None:
        self._history.clear()

    def parse(self, text: str) -> Intent | None:
        return self.parse_stream(text, on_token=None)

    def parse_stream(
        self,
        text: str,
        on_token: Callable[[str], None] | None = None,
    ) -> Intent | None:
        text = text.strip()
        if not text:
            return None
        try:
            raw = self._backend.chat([ROUTER, Message("user", text)],
               json_schema=ROUTE_SCHEMA).text
            route = parse_route(raw)
            if route is None:
                log.warning("unusable router output: %r", raw[:100])
                return None
            intent, argument = route
            if intent == CHAT:
                return self._chat(text, on_token=on_token)
            if not _EVIDENCE[intent].search(normalize(text)):
                log.info("rejected %s for %r: no supporting words, treating as chat",
                    intent, text)
                return self._chat(text, on_token=on_token)
            return _to_intent(intent, argument)
        except LLMError as e:
            log.warning("LLM unavailable: %s", e)
            return None

    def _chat(
        self,
        text: str,
        on_token: Callable[[str], None] | None = None,
    ) -> Intent | None:
        messages = [_chat_system(), *self._history, Message("user", text)]
        stream_fn = getattr(self._backend, "chat_stream", None) if on_token is not None else None
        if callable(stream_fn):
            parts: list[str] = []
            for delta in stream_fn(messages):
                if delta:
                    parts.append(delta)
                    on_token(delta)
            answer = "".join(parts).strip()
        else:
            answer = self._backend.chat(messages).text
        if not answer:
            return None
        self._history.append(Message("user", text))
        self._history.append(Message("assistant", answer))
        return Intent("chat_reply", {"text": answer}, confidence=0.7)
