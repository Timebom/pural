from collections.abc import Callable
from datetime import datetime
import re

from assistant.core.intents import CLASSIFIER_INTENTS, UNKNOWN_INTENT, normalize
from assistant.core.parsing import NUMBER_WORDS, parse_duration, parse_number, words_to_digits
from assistant.core.timeparse import parse_when, repeat_phrase, split_repeat
from assistant.interfaces import Intent
from assistant.tools.calendar import parse_calendar_query

_ALL_WORDS = {"all", "every", "everything"}
_NUMBER_TOKEN = re.compile(r"^\d+(?:\.\d+)?$")
_DURATION_WORDS = (
    {
        "second", "seconds", "sec", "secs",
        "minute", "minutes", "min", "mins",
        "hour", "hours", "hr", "hrs",
        "and", "a", "an", "half",
    }
    | NUMBER_WORDS
)

_MORNING_RE = re.compile(r"\bin\s+the\s+morning\b")
_PM_PART_RE = re.compile(r"\b(?:in\s+the\s+(?:afternoon|evening)|at\s+night)\b")

_REMINDER_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:set|add|create|make|save|put)\s+(?:a|an)\s+reminder\s+(?:for\s+me\s+)?(?:to|about|for|that)\s+"
    r"|remind\s+me\s+(?:to|about|that)\s+"
    r"|don'?t\s+let\s+me\s+forget\s+(?:to|about|that)\s+"
    r"|remember\s+to\s+"
    r"|(?:note|jot|write)\s+down\s+(?:(?:a\s+)?reminder\s+)?(?:to\s+|about\s+)?"
    r"|make\s+sure\s+i\s+"
    r"|note\s+to\s+self\s+(?:to\s+)?)"
)

_DELETE_REMINDER_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:delete|cancel|remove|clear|drop|forget)\s+"
    r"(?:(?:my|the)\s+)?(?:reminders?\s+(?:about|to|for)\s+)?"
)
_DELETE_REMINDER_SUFFIX_RE = re.compile(r"\s+reminders?\s*$")

_WEATHER_LOC_RE = re.compile(
    r"\b(?:in|at|for)\s+(?P<loc>.+?)(?:\s+(?:right\s+now|today|tomorrow|currently|this\s+week))?\s*$"
)
_WEATHER_NON_PLACE = {"today", "tomorrow", "now", "right now", "here", "outside", "this week", "the day"}

_SEARCH_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:search|look\s+up|google|find|browse)\s+"
    r"(?:(?:the\s+)?(?:web|internet|online)\s+)?"
    r"(?:for\s+)?"
)
_SEARCH_SUFFIX_RE = re.compile(r"\s+(?:online|on\s+the\s+(?:web|internet))\s*$")

_CAL_NEXT_RE = re.compile(r"\b(?:next\s+(?:calendar\s+)?(?:event|meeting|appointment)|upcoming)\b")
_CAL_WHEN_RE = re.compile(
    r"\b(?P<when>(?:this|next)\s+week|today|tomorrow"
    r"|(?:next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"|(?:january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|"
    r"august|aug|september|sep|sept|october|oct|november|nov|december|dec)\s+\d{1,2}(?:st|nd|rd|th)?"
    r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:january|jan|february|feb|march|mar|april|apr|may|june|jun|"
    r"july|jul|august|aug|september|sep|sept|october|oct|november|nov|december|dec))\b"
)

_CALC_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:what\s+do\s+you\s+get\s+(?:if|when)\s+you\s+"
    r"|what(?:'s| is)\s+|how\s+much\s+is\s+|tell\s+me\s+(?:what\s+)?"
    r"|calculate\s+|compute\s+|solve\s+|figure\s+out\s+)"
)
_CALC_VERB_PATTERNS = [
    (re.compile(r"^multiply\s+(.+?)\s+(?:by|and)\s+(.+)$"), r"\1 times \2"),
    (re.compile(r"^divide\s+(.+?)\s+by\s+(.+)$"), r"\1 divided by \2"),
    (re.compile(r"^add\s+(.+?)\s+(?:and|to)\s+(.+)$"), r"\1 plus \2"),
    (re.compile(r"^subtract\s+(.+?)\s+from\s+(.+)$"), r"\2 minus \1"),
]

_STATUS_PATTERNS = (
    ("battery", re.compile(r"\b(?:battery|charg\w*)\b")),
    ("cpu", re.compile(r"\b(?:cpu|processor|slow)\b")),
    ("memory", re.compile(r"\b(?:memory|ram)\b")),
    ("disk", re.compile(r"\b(?:disk|storage|hard\s+drive|drive|space|full)\b")),
)

_OPEN_APP_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:open|launch|start|run|fire\s+up|bring\s+up|boot\s+up|pull\s+up|load|pop\s+open)\s+"
    r"(?:up\s+)?(?:(?:the|my|an?|that)\s+)?"
    r"(?:(?:app|application|program)\s+)?"
)
_OPEN_APP_SUFFIX_RE = re.compile(r"\s+(?:app|application|program|for\s+me|right\s+now)\s*$")
_OPEN_APP_EMPTY = {"app", "application", "program", "something", "an app", "the app", ""}

_DEFINE_PATTERNS = (
    re.compile(r"\b(?:definition|meaning|synonyms?|antonyms?)\s+(?:of|for)\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\b"),
    re.compile(r"\bwhat\s+does\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s+mean\b"),
    re.compile(r"\b(?:define|dictionary)\s+(?:(?:entry\s+)?for\s+)?(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\b"),
    re.compile(r"\blook\s+up\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\s+in\s+(?:the\s+)?dictionary\b"),
    re.compile(r"\bmeaning\s+behind\s+(?:the\s+word\s+)?(?P<word>[a-z][a-z'-]*)\b"),
    re.compile(r"\bword\s+(?P<word>[a-z][a-z'-]*)\b"),
)
_DEFINE_STOP = {"a", "an", "the", "word", "this", "that", "it", "me", "in", "of", "for"}

_TAKE_NOTE_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:take|save|write|make|add|create|jot(?:\s+down)?|record|put\s+down|keep|store|log)\s+"
    r"(?:down\s+)?(?:a\s+|an\s+|the\s+|my\s+)?(?:quick\s+|new\s+|short\s+)?notes?\s*"
    r"(?:saying|that|about|for|titled)?\s*"
    r"|(?:jot|write|note|put)\s+down\s+(?:that\s+)?"
    r"|note\s+this\s+(?:down\s+)?)"
)

_DELETE_NOTE_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:delete|remove|clear|erase|wipe|drop|trash|discard|get\s+rid\s+of|scratch)\s+"
    r"(?:out\s+)?(?:(?:my|the|a|an|saved|quick)\s+)*"
    r"(?:notes?\s*(?:about|for|titled|named|saying)?\s*)?"
)
_DELETE_NOTE_SUFFIX_RE = re.compile(r"\s+(?:quick\s+|saved\s+)?notes?\s*$")

_FIND_FILES_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:find|locate|search|look\s+for|hunt\s+for|dig\s+up|pull\s+up|where\s+(?:is|are))\s+"
    r"(?:(?:through|in|on)\s+)?"
    r"(?:(?:my|the|local|this|a|an)\s+)*"
    r"(?:(?:computer|disk|drive|pc|laptop|mac|files?|documents?|folders?)\s+)*"
    r"(?:(?:for|named|called|matching)\s+)?)"
)
_FIND_FILES_SUFFIX_RE = re.compile(r"\s+(?:on\s+(?:my|this)\s+(?:computer|laptop|pc|mac|disk|drive)|for\s+me)\s*$")
_FIND_FILES_EMPTY = {"file", "files", "folder", "folders", "document", "documents", "directory", ""}

_OPEN_FOLDER_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:open|show|browse|go\s+to|pull\s+up|bring\s+up|launch|take\s+me\s+to|pop\s+open)\s+"
    r"(?:up\s+)?(?:me\s+)?(?:(?:the|my|that)\s+)?"
)
_OPEN_FOLDER_SUFFIX_RE = re.compile(r"\s+(?:folder|directory|dir|for\s+me)\s*$")

_COPY_SUFFIX_RE = re.compile(r"\s+(?:to|into|on|onto)\s+(?:my\s+|the\s+)?clipboard\s*$")
_COPY_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:copy|put|place|store|send)\s+"
    r"(?:(?:to|into|on|onto)\s+(?:my\s+|the\s+)?clipboard\s+)?"
    r"(?:(?:this|the\s+text|the\s+phrase)\s+)?"
)


def _duration_span(cleaned: str) -> str | None:
    """Extract the cleanest duration phrase ('five minutes', 'two and a half hours') from text."""
    target = parse_duration(cleaned)
    if target is None:
        return None
    tokens = cleaned.replace("-", " ").split()
    best: str | None = None
    for i in range(len(tokens)):
        if tokens[i] not in _DURATION_WORDS and not _NUMBER_TOKEN.match(tokens[i]):
            continue
        for j in range(i + 1, len(tokens) + 1):
            tok = tokens[j - 1]
            if tok not in _DURATION_WORDS and not _NUMBER_TOKEN.match(tok):
                break
            candidate = " ".join(tokens[i:j])
            if parse_duration(candidate) == target:
                if best is None or len(candidate) < len(best):
                    best = candidate
                break
    return best or cleaned


def _time_span(text: str, now: datetime) -> str | None:
    """Find the longest valid time phrase (for parse_when) inside an utterance."""
    normalized = _MORNING_RE.sub("am", text)
    normalized = _PM_PART_RE.sub("pm", normalized)
    tokens = normalized.split()
    best: tuple[int, str] | None = None
    for i in range(len(tokens)):
        for j in range(len(tokens), i, -1):
            candidate = " ".join(tokens[i:j])
            if parse_when(candidate, now) is not None:
                # Prefer longer spans ("tomorrow at 7 am" over "7 am")
                length = j - i
                if best is None or length > best[0]:
                    best = (length, candidate)
                break
    return best[1] if best is not None else None


def _extract_set_timer(cleaned: str, now: datetime) -> dict[str, str]:
    span = _duration_span(cleaned)
    return {"duration": span} if span else {}


def _extract_cancel_timer(cleaned: str, now: datetime) -> dict[str, str]:
    if set(cleaned.split()) & _ALL_WORDS:
        return {"which": "all"}
    span = _duration_span(cleaned)
    return {"which": span} if span else {}


def _extract_set_alarm(cleaned: str, now: datetime) -> dict[str, str]:
    days, remainder = split_repeat(cleaned)
    span = _time_span(remainder, now)
    if span and days:
        return {"when": f"{span} {repeat_phrase(days)}"}
    if span:
        return {"when": span}
    if days:
        return {"repeat": repeat_phrase(days)}
    return {}


def _extract_cancel_alarm(cleaned: str, now: datetime) -> dict[str, str]:
    if set(cleaned.split()) & _ALL_WORDS:
        return {"which": "all"}
    span = _time_span(cleaned, now)
    return {"which": span} if span else {}


def _extract_set_reminder(cleaned: str, now: datetime) -> dict[str, str]:
    stripped = _REMINDER_PREFIX_RE.sub("", cleaned).strip()
    if not stripped or stripped == cleaned:
        return {}
    return {"text": stripped}


def _extract_delete_reminder(cleaned: str, now: datetime) -> dict[str, str]:
    if set(cleaned.split()) & _ALL_WORDS:
        return {"task": "all"}
    stripped = _DELETE_REMINDER_PREFIX_RE.sub("", cleaned)
    stripped = _DELETE_REMINDER_SUFFIX_RE.sub("", stripped).strip()
    if not stripped or stripped in ("reminder", "reminders", "my", "the"):
        return {}
    return {"task": stripped}


def _extract_get_weather(cleaned: str, now: datetime) -> dict[str, str]:
    slots: dict[str, str] = {}
    match = _WEATHER_LOC_RE.search(cleaned)
    if match:
        loc = match.group("loc").strip()
        if loc and loc not in _WEATHER_NON_PLACE:
            slots["location"] = loc
    if re.search(r"\btomorrow\b", cleaned) and "tomorrow" not in slots.get("location", ""):
        slots["day"] = "tomorrow"
    return slots


def _extract_web_search(cleaned: str, now: datetime) -> dict[str, str]:
    stripped = _SEARCH_PREFIX_RE.sub("", cleaned)
    stripped = _SEARCH_SUFFIX_RE.sub("", stripped).strip()
    if not stripped or stripped in ("search", "look up", "google", "the web", "the internet", "online"):
        return {}
    return {"query": stripped}


def _extract_get_calendar(cleaned: str, now: datetime) -> dict[str, str]:
    if _CAL_NEXT_RE.search(cleaned):
        return {"when": "next"}
    match = _CAL_WHEN_RE.search(cleaned)
    if match:
        when = match.group("when").strip()
        if parse_calendar_query(when, now) is not None:
            return {"when": when}
    return {}


def _extract_set_volume(cleaned: str, now: datetime) -> dict[str, str]:
    level = parse_number(cleaned)
    return {"level": str(level)} if level is not None else {}


def _extract_mute_volume(cleaned: str, now: datetime) -> dict[str, str]:
    return {"action": "unmute"} if re.search(r"\bunmute\b", cleaned) else {}


def _extract_calculate(cleaned: str, now: datetime) -> dict[str, str]:
    expr = cleaned
    for _ in range(3):
        updated = _CALC_PREFIX_RE.sub("", expr).strip()
        if updated == expr:
            break
        expr = updated
    for pattern, repl in _CALC_VERB_PATTERNS:
        if pattern.match(expr):
            expr = pattern.sub(repl, expr)
            break
    if not re.search(r"\d", words_to_digits(expr)):
        return {}
    return {"expression": expr}


def _extract_system_status(cleaned: str, now: datetime) -> dict[str, str]:
    for topic, pattern in _STATUS_PATTERNS:
        if pattern.search(cleaned):
            return {"what": topic}
    return {}


def _extract_open_app(cleaned: str, now: datetime) -> dict[str, str]:
    app = _OPEN_APP_PREFIX_RE.sub("", cleaned)
    app = _OPEN_APP_SUFFIX_RE.sub("", app).strip()
    if app in _OPEN_APP_EMPTY:
        return {}
    return {"app": app}


def _extract_define_word(cleaned: str, now: datetime) -> dict[str, str]:
    for pattern in _DEFINE_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            word = match.group("word").strip()
            if word and word not in _DEFINE_STOP:
                return {"word": word}
    return {}


def _extract_take_note(cleaned: str, now: datetime) -> dict[str, str]:
    text = _TAKE_NOTE_PREFIX_RE.sub("", cleaned).strip()
    if not text or text == cleaned or text in ("note", "a note", "quick note"):
        return {}
    return {"text": text}


def _extract_delete_note(cleaned: str, now: datetime) -> dict[str, str]:
    words = set(cleaned.split())
    if words & _ALL_WORDS:
        return {"query": "all"}
    if words & {"last", "latest", "recent", "newest"}:
        return {"query": "last"}
    stripped = _DELETE_NOTE_PREFIX_RE.sub("", cleaned)
    stripped = _DELETE_NOTE_SUFFIX_RE.sub("", stripped).strip()
    if not stripped or stripped in ("note", "notes", "my", "the", "saved", "quick"):
        return {}
    return {"query": stripped}


def _extract_find_files(cleaned: str, now: datetime) -> dict[str, str]:
    query = _FIND_FILES_SUFFIX_RE.sub("", cleaned)
    query = _FIND_FILES_PREFIX_RE.sub("", query).strip()
    if query in _FIND_FILES_EMPTY:
        return {}
    # Preserve folder cue if the original text explicitly asked for a folder/directory
    if re.search(r"\b(?:folder|folders|directory)\b", cleaned) and not re.search(
        r"\b(?:folder|folders|directory)\b", query
    ):
        query = f"{query} folder"
    return {"query": query}


def _extract_open_folder(cleaned: str, now: datetime) -> dict[str, str]:
    folder = _OPEN_FOLDER_PREFIX_RE.sub("", cleaned)
    folder = _OPEN_FOLDER_SUFFIX_RE.sub("", folder).strip()
    if not folder or folder in ("folder", "directory", "dir", "my", "the"):
        return {}
    return {"folder": folder}


def _extract_copy_text(cleaned: str, now: datetime) -> dict[str, str]:
    stripped = _COPY_SUFFIX_RE.sub("", cleaned)
    stripped = _COPY_PREFIX_RE.sub("", stripped).strip()
    if not stripped or stripped in ("copy", "put", "place", "store", "send", "clipboard", "my clipboard", "the clipboard", "this"):
        return {}
    return {"text": stripped}


def _extract_clipboard_action(cleaned: str, now: datetime) -> dict[str, str]:
    if re.search(r"\b(?:note|notes|save)\b", cleaned):
        return {"action": "save_note"}
    trans = re.search(r"\btranslate\b.*", cleaned)
    if trans:
        return {"action": trans.group(0).strip()}
    if re.search(r"\b(?:bullet|bullets|key\s+points?|list)\b", cleaned):
        return {"action": "bullet points"}
    if re.search(r"\b(?:fix|grammar|proofread|spell\w*)\b", cleaned):
        return {"action": "fix grammar"}
    if re.search(r"\b(?:rewrite|rephrase|polish|improve|clean\s+up)\b", cleaned):
        return {"action": "rewrite"}
    if re.search(r"\b(?:explain|break\s+down|what\s+does)\b", cleaned):
        return {"action": "explain"}
    if re.search(r"\b(?:summar\w*|tldr|brief|shorten|condense)\b", cleaned):
        return {"action": "summarize"}
    return {"action": "summarize"}


def _no_slots(cleaned: str, now: datetime) -> dict[str, str]:
    return {}


Extractor = Callable[[str, datetime], dict[str, str]]

EXTRACTORS: dict[str, Extractor] = {
    "get_time": _no_slots,
    "get_date": _no_slots,
    "set_timer": _extract_set_timer,
    "list_timers": _no_slots,
    "cancel_timer": _extract_cancel_timer,
    "set_alarm": _extract_set_alarm,
    "list_alarms": _no_slots,
    "cancel_alarm": _extract_cancel_alarm,
    "set_reminder": _extract_set_reminder,
    "list_reminders": _no_slots,
    "delete_reminder": _extract_delete_reminder,
    "get_weather": _extract_get_weather,
    "web_search": _extract_web_search,
    "get_calendar": _extract_get_calendar,
    "play_music": _no_slots,
    "pause_music": _no_slots,
    "next_track": _no_slots,
    "previous_track": _no_slots,
    "now_playing": _no_slots,
    "set_volume": _extract_set_volume,
    "volume_up": _no_slots,
    "volume_down": _no_slots,
    "mute_volume": _extract_mute_volume,
    "calculate": _extract_calculate,
    "tell_joke": _no_slots,
    "system_status": _extract_system_status,
    "open_app": _extract_open_app,
    "define_word": _extract_define_word,
    "take_note": _extract_take_note,
    "list_notes": _no_slots,
    "delete_note": _extract_delete_note,
    "find_files": _extract_find_files,
    "open_folder": _extract_open_folder,
    "read_clipboard": _no_slots,
    "copy_text": _extract_copy_text,
    "clear_clipboard": _no_slots,
    "clipboard_action": _extract_clipboard_action,
}


def extract_slots(intent_name: str, text: str, now: datetime | None = None) -> dict[str, str]:
    """Extract tool slots from raw text given a predicted intent name."""
    extractor = EXTRACTORS.get(intent_name)
    if extractor is None:
        return {}
    cleaned = normalize(text)
    if not cleaned:
        return {}
    return extractor(cleaned, now or datetime.now())


def build_intent(
    intent_name: str,
    text: str,
    confidence: float = 0.8,
    now: datetime | None = None,
) -> Intent | None:
    """Turn a classifier label + raw utterance into a dispatchable Intent.

    Returns None for 'unknown' or rules-only intents (shutdown/suspend)."""
    if intent_name == UNKNOWN_INTENT or intent_name not in EXTRACTORS:
        return None
    return Intent(intent_name, extract_slots(intent_name, text, now=now), confidence)
