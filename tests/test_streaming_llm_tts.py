import threading
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from assistant.config import RemindersSettings, Settings, ToolsSettings
from assistant.controller import AssistantController, AssistantEvent
from assistant.core.chain import ChainEngine
from assistant.core.llm_engine import LLMEngine
from assistant.core.rules import build_default_engine
from assistant.llm.base import LLMError, LLMResponse, Message
from assistant.llm.lmstudio_backend import LMStudioBackend
from assistant.llm.ollama_backend import OllamaBackend
from assistant.server import create_app
from assistant.speaker import SentenceBuffer, Speaker


def test_sentence_buffer_handles_chunks_abbreviations_decimals_and_flush():
    buf = SentenceBuffer()
    tokens = [
        "Dr. ", "Smith ", "measured ", "3.14 ", "meters. ",
        "That ", "was ", "fast! ",
        "Wait, ", "really?\n\nFinal ", "line",
    ]
    out: list[str] = []
    for tok in tokens:
        out.extend(buf.feed(tok))
    tail = buf.flush()
    if tail:
        out.append(tail)

    assert out == [
        "Dr. Smith measured 3.14 meters.",
        "That was fast!",
        "Wait, really?",
        "Final line",
    ]


def test_sentence_buffer_breaks_long_unpunctuated_run_at_clause():
    buf = SentenceBuffer(max_chars=60, eager_first=False)
    text = (
        "This is a very long clause without a period yet, "
        "followed by even more words that keep streaming onward"
    )
    out = buf.feed(text)
    assert out == ["This is a very long clause without a period yet,"]
    assert buf.flush() == "followed by even more words that keep streaming onward"


def test_sentence_buffer_eager_first_clause_and_markdown_cleanup():
    buf = SentenceBuffer(eager_first=True, first_min_chars=18)
    # Does NOT split inside "1,000", DOES flush immediately at first real comma clause >= 18 chars
    assert buf.feed("In 1,000 ") == []
    assert buf.feed("quiet arcades, ") == ["In 1,000 quiet arcades,"]
    # Subsequent chunk waits for full sentence boundary (ignores comma) and strips markdown
    assert buf.feed("a **retro** computer, `Pural`, ") == []
    assert buf.feed("woke up! ") == ["a retro computer, Pural, woke up!"]
    assert buf.feed("Line one has enough words here\nLine two") == ["Line one has enough words here"]
    assert buf.flush() == "Line two"


def test_ollama_backend_chat_stream_yields_deltas():
    backend = OllamaBackend(model="llama3.2")

    class FakeClient:
        def chat(self, *, stream=False, **_kw):
            assert stream is True
            yield SimpleNamespace(message=SimpleNamespace(content="Hello "))
            yield SimpleNamespace(message=SimpleNamespace(content="world!"))
            yield SimpleNamespace(message=SimpleNamespace(content=""))

    backend._client = FakeClient()
    chunks = list(backend.chat_stream([Message("user", "hi")]))
    assert chunks == ["Hello ", "world!"]


def test_lmstudio_backend_chat_stream_parses_sse_and_errors():
    sse_payload = (
        ": keepalive\n\n"
        'data: {"choices":[{"delta":{"content":"First "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"sentence."}}]}\n\n'
        "data: [DONE]\n\n"
    ).encode("utf-8")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(200, content=sse_payload, headers={"content-type": "text/event-stream"})

    backend = LMStudioBackend(
        model="llama-3.2",
        host="http://localhost:1234",
        client=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    assert list(backend.chat_stream([Message("user", "hi")])) == ["First ", "sentence."]

    err_backend = LMStudioBackend(
        model="llama-3.2",
        host="http://localhost:1234",
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(500, json={"error": {"message": "overloaded"}})
            )
        ),
    )
    with pytest.raises(LLMError, match="overloaded"):
        list(err_backend.chat_stream([Message("user", "hi")]))


def test_speaker_say_stream_pipelines_and_supports_stop():
    synthesized: list[str] = []
    played: list[int] = []
    starts = 0

    class DummyTTS:
        def synthesize(self, text: str):
            synthesized.append(text)
            return np.full(len(text), 0.1, dtype=np.float32), 22050

    def fake_player(samples, rate, stop_event=None):
        played.append(len(samples))
        return not (stop_event and stop_event.is_set())

    speaker = Speaker(DummyTTS(), player=fake_player)

    def _on_start():
        nonlocal starts
        starts += 1

    ok = speaker.say_stream(["Hello there.", "How are you?"], on_start=_on_start)
    assert ok is True
    assert starts == 1
    assert synthesized == ["Hello there.", "How are you?"]
    assert len(played) == 2

    # Interruption mid-stream aborts remaining sentences cleanly
    synthesized.clear()
    played.clear()
    first_playing = threading.Event()
    allow_resume = threading.Event()

    def slow_player(samples, rate, stop_event=None):
        played.append(len(samples))
        first_playing.set()
        if stop_event is not None:
            stop_event.wait(timeout=2.0)
            return not stop_event.is_set()
        allow_resume.wait(timeout=2.0)
        return True

    interruptible = Speaker(DummyTTS(), player=slow_player)
    result_holder: list[bool] = []

    def _gen():
        yield "Sentence one."
        yield "Sentence two."
        yield "Sentence three."

    t = threading.Thread(target=lambda: result_holder.append(interruptible.say_stream(_gen())))
    t.start()
    assert first_playing.wait(timeout=2.0)
    assert interruptible.stop() is True
    t.join(timeout=2.0)
    assert result_holder == [False]
    assert len(played) == 1


def test_controller_streams_tokens_and_starts_tts_before_stream_ends(tmp_path):
    first_sentence_spoken = threading.Event()
    spoken_chunks: list[str] = []

    class StreamingBackend:
        def check(self):
            return None

        def chat(self, messages, tools=None, json_schema=None):
            if json_schema is not None:
                return LLMResponse('{"intent": "chat", "argument": ""}')
            return LLMResponse("fallback")

        def chat_stream(self, messages):
            yield "Hello "
            yield "world. "
            # Prove Sentence #1 starts speaking BEFORE Sentence #2 is even generated!
            assert first_sentence_spoken.wait(timeout=2.0), "TTS did not start before stream ended"
            yield "Second "
            yield "sentence!"

    class TrackingTTS:
        def synthesize(self, text: str):
            spoken_chunks.append(text)
            return np.ones(8, dtype=np.float32), 22050

    def fake_player(samples, rate, stop_event=None):
        first_sentence_spoken.set()
        return True

    cfg = Settings(
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    engine = ChainEngine(build_default_engine(), LLMEngine(StreamingBackend()))
    speaker = Speaker(TrackingTTS(), player=fake_player)
    ctrl = AssistantController(cfg, speaker=speaker, engine=engine)
    events: list[AssistantEvent] = []
    ctrl.subscribe(events.append)

    try:
        reply = ctrl.handle_text("tell me something cool", speak=True)
        assert reply.text == "Hello world. Second sentence!"
        assert spoken_chunks == ["Hello world.", "Second sentence!"]

        deltas = [e.text for e in events if e.kind == "assistant_delta"]
        assert "".join(deltas) == "Hello world. Second sentence!"
        finals = [e.text for e in events if e.kind == "assistant"]
        assert finals == ["Hello world. Second sentence!"]
        states = [e.state for e in events if e.kind == "state"]
        assert "thinking" in states and "speaking" in states and states[-1] == "idle"
    finally:
        ctrl.close()


def test_websocket_broadcasts_assistant_delta_without_polluting_history(tmp_path):
    class StreamingBackend:
        def check(self):
            return None

        def chat(self, messages, tools=None, json_schema=None):
            return LLMResponse('{"intent": "chat", "argument": ""}')

        def chat_stream(self, messages):
            yield "Hi "
            yield "there!"

    cfg = Settings(
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    engine = ChainEngine(build_default_engine(), LLMEngine(StreamingBackend()))
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=lambda c: AssistantController(c, speaker=None, engine=engine),
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            ws.send_json({"type": "chat", "text": "say hello", "speak": False})

            seen: list[dict] = []
            for _ in range(15):
                frame = ws.receive_json()
                seen.append(frame)
                if frame["type"] == "assistant":
                    break

            deltas = [f["text"] for f in seen if f["type"] == "assistant_delta"]
            assert deltas == ["Hi ", "there!"]
            finals = [f["text"] for f in seen if f["type"] == "assistant"]
            assert finals == ["Hi there!"]

        # History contains only the user prompt and finalized assistant reply (no deltas)
        hist = client.get("/api/history").json()["history"]
        assert [item["type"] for item in hist] == ["user", "assistant"]
        assert hist[-1]["text"] == "Hi there!"
