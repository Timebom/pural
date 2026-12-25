import io
import wave

import httpx
import numpy as np
import pytest

from assistant.tools.dictionary import (
    DictionaryTool,
    clean_word,
    decode_audio_bytes,
    fetch_pronunciation_audio,
    is_allowed_audio_url,
    parse_dictionary_entries,
)

SAMPLE_LOVE_PAYLOAD = [
    {
        "word": "love",
        "phonetic": "/lʌv/",
        "phonetics": [
            {"text": "/lʌv/", "audio": ""},
            {"text": "/lʌv/", "audio": "//ssl.gstatic.com/dictionary/static/sounds/20200429/love--_us_1.mp3"},
        ],
        "meanings": [
            {
                "partOfSpeech": "noun",
                "definitions": [
                    {
                        "definition": "Strong affection.",
                        "synonyms": ["fondness"],
                        "antonyms": ["indifference"],
                    },
                    {
                        "definition": "A term of friendly address, regardless of feelings.",
                        "example": "Hello love, how can I help you?",
                        "synonyms": ["darling", "honey"],
                        "antonyms": [],
                    },
                ],
                "synonyms": ["baby", "darling", "lover"],
                "antonyms": ["hate", "hatred"],
            },
            {
                "partOfSpeech": "verb",
                "definitions": [
                    {
                        "definition": "To have a strong affection for (someone or something).",
                        "synonyms": [],
                        "antonyms": [],
                    }
                ],
                "synonyms": ["adore"],
                "antonyms": ["loathe"],
            },
        ],
    }
]


def _make_tool(status: int = 200, payload=SAMPLE_LOVE_PAYLOAD, calls: list[str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        if status != 200:
            return httpx.Response(status, json={"title": "No Definitions Found"})
        return httpx.Response(200, json=payload)

    return DictionaryTool(client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_clean_word_strips_prefixes_and_punctuation():
    assert clean_word("  the word Love? ") == "love"
    assert clean_word("word serendipity!") == "serendipity"
    assert clean_word("an apple") == "apple"
    assert clean_word("   ") == ""


def test_parse_dictionary_entries_normalizes_audio_and_merges_synonyms():
    card = parse_dictionary_entries(SAMPLE_LOVE_PAYLOAD, fallback_word="love")
    assert card is not None
    assert card["kind"] == "dictionary"
    assert card["word"] == "love"
    assert card["phonetic"] == "/lʌv/"
    assert card["audio"] == "https://ssl.gstatic.com/dictionary/static/sounds/20200429/love--_us_1.mp3"
    assert [m["part_of_speech"] for m in card["meanings"]] == ["noun", "verb"]
    noun = card["meanings"][0]
    assert len(noun["definitions"]) == 2
    assert noun["definitions"][1]["example"] == "Hello love, how can I help you?"
    assert "baby" in noun["synonyms"] and "darling" in noun["synonyms"] and "fondness" in noun["synonyms"]
    assert noun["synonyms"].count("darling") == 1  # deduplicated
    assert "hate" in noun["antonyms"] and "indifference" in noun["antonyms"]


def test_define_word_success_card_and_caching():
    calls: list[str] = []
    tool = _make_tool(calls=calls)

    res = tool.define_word({"word": "love"})
    assert res.ok
    assert res.message == "Love, as a noun, means strong affection."
    assert res.data["card"]["kind"] == "dictionary"
    assert res.data["card"]["word"] == "love"

    # Second lookup hits in-memory cache
    res2 = tool.define_word({"word": "the word LOVE"})
    assert res2.ok and res2.data["card"] == res.data["card"]
    assert len(calls) == 1


def test_define_word_followup_not_found_and_network_errors():
    tool = _make_tool()
    ask = tool.define_word({})
    assert not ask.ok and ask.follow_up is not None and ask.follow_up.slot == "word"

    missing = _make_tool(status=404).define_word({"word": "asdfghjkl"})
    assert not missing.ok and "couldn't find a definition for asdfghjkl" in missing.message

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    net_err = DictionaryTool(client=httpx.Client(transport=httpx.MockTransport(broken))).define_word({"word": "love"})
    assert not net_err.ok and "couldn't reach the dictionary service" in net_err.message


def _make_wav_bytes(samples: int = 800, rate: int = 16_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes((np.zeros(samples, dtype=np.int16)).tobytes())
    return buf.getvalue()


def test_pronunciation_audio_url_allowlist_and_pyav_decode():
    assert is_allowed_audio_url("https://api.dictionaryapi.dev/media/sounds/en/love-us.mp3")
    assert is_allowed_audio_url("https://ssl.gstatic.com/dictionary/static/sounds/20200429/love--_us_1.mp3")
    assert not is_allowed_audio_url("http://api.dictionaryapi.dev/media/sounds/en/love-us.mp3")
    assert not is_allowed_audio_url("https://evil.example.com/clip.mp3")

    wav_bytes = _make_wav_bytes(800, 16_000)
    pcm, rate = decode_audio_bytes(wav_bytes)
    assert rate == 16_000 and pcm.dtype == np.float32 and len(pcm) == 800

    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=wav_bytes)))
    fetched = fetch_pronunciation_audio("//ssl.gstatic.com/dictionary/static/sounds/love.wav", client=client)
    assert fetched is not None and fetched[1] == 16_000 and len(fetched[0]) == 800
    assert fetch_pronunciation_audio("https://evil.example.com/love.wav", client=client) is None
