"""Online English dictionary tool backed by https://dictionaryapi.dev/ (Free Dictionary API)."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote

import httpx

from assistant.interfaces import FollowUp, ToolResult

log = logging.getLogger(__name__)

DICTIONARY_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"

_WORD_PREFIX = re.compile(r"^(?:the\s+word|word|the|an?)\s+", re.IGNORECASE)
_EDGE_PUNCT = re.compile(r"^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$")


def clean_word(raw: str) -> str:
    """Clean spoken dictionary queries like 'the word love?' -> 'love'."""
    text = raw.strip()
    text = _WORD_PREFIX.sub("", text).strip()
    text = _EDGE_PUNCT.sub("", text).strip().lower()
    return text


def _normalize_audio_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    return url


def _dedupe(items: list[str], limit: int = 6) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        clean = item.strip()
        low = clean.lower()
        if clean and low not in seen:
            seen.add(low)
            out.append(clean)
            if len(out) >= limit:
                break
    return out


def parse_dictionary_entries(payload: Any, fallback_word: str) -> dict[str, Any] | None:
    """Extract normalized word, phonetic, audio URL, and grouped meanings for a DictionaryCard."""
    if not isinstance(payload, list) or not payload:
        return None

    word = fallback_word
    phonetic = ""
    audio = ""
    by_pos: dict[str, dict[str, Any]] = {}
    pos_order: list[str] = []

    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("word"), str) and entry["word"].strip():
            word = entry["word"].strip()

        if not phonetic and isinstance(entry.get("phonetic"), str):
            phonetic = entry["phonetic"].strip()

        for ph in entry.get("phonetics") or ():
            if not isinstance(ph, dict):
                continue
            if not phonetic and isinstance(ph.get("text"), str) and ph["text"].strip():
                phonetic = ph["text"].strip()
            if not audio and isinstance(ph.get("audio"), str) and ph["audio"].strip():
                audio = _normalize_audio_url(ph["audio"])

        for meaning in entry.get("meanings") or ():
            if not isinstance(meaning, dict):
                continue
            pos = str(meaning.get("partOfSpeech") or "").strip().lower()
            if not pos:
                continue
            if pos not in by_pos:
                if len(pos_order) >= 4:
                    continue
                pos_order.append(pos)
                by_pos[pos] = {
                    "part_of_speech": pos,
                    "definitions": [],
                    "synonyms": [],
                    "antonyms": [],
                }
            bucket = by_pos[pos]
            bucket["synonyms"].extend(s for s in (meaning.get("synonyms") or ()) if isinstance(s, str))
            bucket["antonyms"].extend(a for a in (meaning.get("antonyms") or ()) if isinstance(a, str))

            for defn in meaning.get("definitions") or ():
                if not isinstance(defn, dict):
                    continue
                text = str(defn.get("definition") or "").strip()
                if not text:
                    continue
                bucket["synonyms"].extend(s for s in (defn.get("synonyms") or ()) if isinstance(s, str))
                bucket["antonyms"].extend(a for a in (defn.get("antonyms") or ()) if isinstance(a, str))
                if len(bucket["definitions"]) < 4:
                    example_raw = defn.get("example")
                    example = example_raw.strip() if isinstance(example_raw, str) and example_raw.strip() else None
                    bucket["definitions"].append({"definition": text, "example": example})

    meanings: list[dict[str, Any]] = []
    for pos in pos_order:
        bucket = by_pos[pos]
        if not bucket["definitions"]:
            continue
        meanings.append({
            "part_of_speech": bucket["part_of_speech"],
            "definitions": bucket["definitions"],
            "synonyms": _dedupe(bucket["synonyms"], limit=6),
            "antonyms": _dedupe(bucket["antonyms"], limit=6),
        })

    if not meanings:
        return None

    return {
        "kind": "dictionary",
        "word": word,
        "phonetic": phonetic,
        "audio": audio,
        "meanings": meanings,
    }


def _spoken_summary(card: dict[str, Any]) -> str:
    first = card["meanings"][0]
    pos = first["part_of_speech"]
    defn = first["definitions"][0]["definition"].rstrip(".")
    word_title = card["word"].capitalize()
    article = "an" if pos[:1] in "aeiou" else "a"
    return f"{word_title}, as {article} {pos}, means {defn[0].lower() + defn[1:] if len(defn) > 1 else defn}."


class DictionaryTool:
    def __init__(self, timeout: float = 8.0, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=timeout)
        self._cache: dict[str, dict[str, Any]] = {}

    def define_word(self, slots: dict[str, str]) -> ToolResult:
        word = clean_word(slots.get("word", ""))
        ask = FollowUp("define_word", "word")
        if not word or word in ("word", "meaning", "definition", "dictionary"):
            return ToolResult(False, "Which word would you like me to define?", follow_up=ask)

        cached = self._cache.get(word)
        if cached is not None:
            return ToolResult(True, _spoken_summary(cached), {"word": cached["word"], "card": cached})

        url = DICTIONARY_URL.format(word=quote(word, safe=""))
        try:
            response = self._client.get(url)
            if response.status_code == 404:
                return ToolResult(False, f"I couldn't find a definition for {word}.")
            response.raise_for_status()
            card = parse_dictionary_entries(response.json(), fallback_word=word)
            if card is None:
                return ToolResult(False, f"I couldn't find a definition for {word}.")
            self._cache[word] = card
            return ToolResult(True, _spoken_summary(card), {"word": card["word"], "card": card})
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.warning("dictionary lookup failed for %r: %s", word, e)
            return ToolResult(False, "I couldn't reach the dictionary service right now.")
