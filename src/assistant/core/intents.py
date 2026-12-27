import re
from dataclasses import dataclass

from assistant.interfaces import Intent

# Frozen v1.1 intent taxonomy — single source of truth for rules, slot extractors, and CNN classifier.
# Safety-critical power commands are NEVER classified by ML models (rules-only).
RULES_ONLY_INTENTS: tuple[str, ...] = ("shutdown", "suspend")
# Explicit action intents handled by Rules + LLM router (intentionally kept out of the 27-class CNN).
RULES_AND_LLM_INTENTS: tuple[str, ...] = (
    "open_app",
    "define_word",
    "take_note",
    "list_notes",
    "delete_note",
    "find_files",
    "open_folder",
    "read_clipboard",
    "copy_text",
    "clear_clipboard",
    "clipboard_action",
)

CLASSIFIER_INTENTS: tuple[str, ...] = (
    "get_time",
    "get_date",
    "set_timer",
    "list_timers",
    "cancel_timer",
    "set_alarm",
    "list_alarms",
    "cancel_alarm",
    "set_reminder",
    "list_reminders",
    "delete_reminder",
    "get_weather",
    "web_search",
    "get_calendar",
    "play_music",
    "pause_music",
    "next_track",
    "previous_track",
    "now_playing",
    "set_volume",
    "volume_up",
    "volume_down",
    "mute_volume",
    "calculate",
    "tell_joke",
    "system_status",
)

UNKNOWN_INTENT = "unknown"
CNN_LABELS: tuple[str, ...] = (*CLASSIFIER_INTENTS, UNKNOWN_INTENT)
ALL_TOOL_INTENTS: frozenset[str] = frozenset(
    (*CLASSIFIER_INTENTS, *RULES_AND_LLM_INTENTS, *RULES_ONLY_INTENTS)
)

_NUM_PUNCT = re.compile(r"(?<!\d)[.:]|[.:](?!\d)")
_HYPHEN_IN_WORD = re.compile(r"(?<=[a-z])-(?=[a-z])")
_UNWANTED = re.compile(r"[^a-z0-9\s.:+\-*/%^']")
_WAKE_PREFIX = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:assistant|pural)\b\s*")
_POLITE = re.compile(r"\b(?:please|kindly)\b")
_SPACES = re.compile(r"\s+")

def normalize(text: str) -> str:
    """Lowercase, strip punctuation and filler so rules see clean text."""
    text = text.lower().replace("’", "'")
    text = _NUM_PUNCT.sub(" ", text)
    text = _HYPHEN_IN_WORD.sub(" ", text)
    text = _UNWANTED.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    text = _WAKE_PREFIX.sub("", text)
    text = _POLITE.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    confidence: float = 1.0


class RuleEngine:
    """Satisfies the IntentEngine protocol: parse(text) -> Intent | None."""

    def __init__(self) -> None:
        self._rules: list[Rule] = []

    def add(self, name: str, pattern: str, confidence: float = 1.0) -> None:
        """Register a rule. Rules are tried in the order they are added."""
        self._rules.append(Rule(name, re.compile(pattern), confidence))

    def parse(self, text: str) -> Intent | None:
        cleaned = normalize(text)
        if not cleaned:
            return None
        for rule in self._rules:
            match = rule.pattern.search(cleaned)
            if match:
                slots = {k: v for k, v in match.groupdict().items() if v is not None}
                return Intent(rule.name, slots, rule.confidence)
        return None
