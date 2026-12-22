import json

import httpx
import pytest

from assistant.config import LLMSettings
from assistant.core.llm_engine import ROUTE_SCHEMA, LLMEngine
from assistant.interfaces import Intent
from assistant.llm.base import LLMError, Message, ToolCall, ToolSpec
from assistant.llm.factory import create_backend
from assistant.llm.lmstudio_backend import LMStudioBackend, _base_url
from assistant.llm.ollama_backend import OllamaBackend


def make_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("host, expected", [
    ("http://localhost:1234", "http://localhost:1234/v1"),
    ("http://localhost:1234/", "http://localhost:1234/v1"),
    ("http://localhost:1234/v1", "http://localhost:1234/v1"),
    ("http://localhost:1234/v1/", "http://localhost:1234/v1"),
])
def test_base_url_normalization(host, expected):
    assert _base_url(host) == expected


def test_check_succeeds_when_model_is_available():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "http://localhost:1234/v1/models"
        return httpx.Response(200, json={"data": [{"id": "llama-3.2-3b-instruct"}]})

    backend = LMStudioBackend("llama-3.2-3b-instruct", client=make_client(handler))
    assert backend.check() is None


def test_check_auto_selects_non_embedding_model_when_blank():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "data": [
                {"id": "text-embedding-nomic-embed-text-v1.5"},
                {"id": "llama-3.2-3b-instruct"},
            ]
        })

    backend = LMStudioBackend("", client=make_client(handler))
    assert backend.check() is None
    assert backend.model == "llama-3.2-3b-instruct"


def test_check_reports_unreachable_server():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    backend = LMStudioBackend("llama-3.2-3b-instruct", client=make_client(handler))
    assert backend.check() == (
        "can't reach LM Studio at http://localhost:1234. Is the local server running?"
    )


def test_check_reports_missing_or_empty_models():
    empty = LMStudioBackend("", client=make_client(lambda req: httpx.Response(200, json={"data": []})))
    assert "no model loaded" in empty.check()

    wrong = LMStudioBackend(
        "missing-model",
        client=make_client(lambda req: httpx.Response(200, json={
            "data": [{"id": "llama-3.2-3b-instruct"}, {"id": "phi-4-mini"}]
        })),
    )
    msg = wrong.check()
    assert "missing-model" in msg
    assert "llama-3.2-3b-instruct, phi-4-mini" in msg


def test_check_reports_http_and_invalid_json_errors():
    http_err = LMStudioBackend(
        "m",
        client=make_client(lambda req: httpx.Response(500, json={"error": {"message": "server busy"}})),
    )
    assert http_err.check() == "LM Studio error (500): server busy"

    bad_json = LMStudioBackend(
        "m",
        client=make_client(lambda req: httpx.Response(200, content=b"not json")),
    )
    assert "unexpected response" in bad_json.check()


def test_chat_sends_structured_output_schema_without_mutating_caller_schema():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "http://localhost:1234/v1/chat/completions"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": '  {"intent":"get_time","argument":""}  '}}]
        })

    backend = LMStudioBackend("llama-3.2-3b-instruct", temperature=0.0, max_tokens=150,
                              client=make_client(handler))
    res = backend.chat([Message("user", "what time is it")], json_schema=ROUTE_SCHEMA)

    assert res.text == '{"intent":"get_time","argument":""}'
    assert res.tool_calls == ()
    assert "additionalProperties" not in ROUTE_SCHEMA   # caller schema untouched

    payload = seen[0]
    assert payload["model"] == "llama-3.2-3b-instruct"
    assert payload["temperature"] == 0.0
    assert payload["max_tokens"] == 150
    assert payload["stream"] is False
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert payload["response_format"]["json_schema"]["schema"]["additionalProperties"] is False


def test_chat_parses_openai_tool_calls():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"id": "1", "type": "function",
                         "function": {"name": "set_timer", "arguments": '{"duration": "5 minutes"}'}},
                        {"id": "2", "type": "function",
                         "function": {"name": "get_time", "arguments": ""}},
                    ],
                }
            }]
        })

    backend = LMStudioBackend("m", client=make_client(handler))
    spec = ToolSpec("set_timer", "Start a timer", {"type": "object", "properties": {"duration": {"type": "string"}}})
    res = backend.chat([Message("user", "timer 5m")], tools=[spec])

    assert seen[0]["tools"][0]["type"] == "function"
    assert seen[0]["tools"][0]["function"]["name"] == "set_timer"
    assert res.text == ""
    assert res.tool_calls == (
        ToolCall("set_timer", {"duration": "5 minutes"}),
        ToolCall("get_time", {}),
    )


@pytest.mark.parametrize("handler, match", [
    (lambda req: (_ for _ in ()).throw(httpx.ConnectError("down")), "down"),
    (lambda req: httpx.Response(400, json={"error": {"message": "No models loaded"}}), "No models loaded"),
    (lambda req: httpx.Response(500, content=b"boom"), "boom"),
    (lambda req: httpx.Response(200, content=b"not json"), "invalid JSON"),
    (lambda req: httpx.Response(200, json={"choices": []}), "unexpected response"),
    (lambda req: httpx.Response(200, json={
        "choices": [{"message": {"tool_calls": [{"function": {"name": "x", "arguments": "{bad"}}]}}]
    }), "invalid tool arguments"),
])
def test_chat_errors_raise_llm_error(handler, match):
    backend = LMStudioBackend("m", client=make_client(handler))
    with pytest.raises(LLMError, match=match):
        backend.chat([Message("user", "hi")])


def test_llm_engine_routes_and_chats_through_lmstudio_backend():
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        if "response_format" in body:
            return httpx.Response(200, json={
                "choices": [{"message": {"content": '{"intent": "chat", "argument": ""}'}}]
            })
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "Paris is the capital of France."}}]
        })

    engine = LLMEngine(LMStudioBackend("llama-3.2-3b-instruct", client=make_client(handler)))
    intent = engine.parse("what is the capital of France")
    assert intent == Intent("chat_reply", {"text": "Paris is the capital of France."}, confidence=0.7)
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]


def test_config_defaults_and_factory_wiring():
    ollama_cfg = LLMSettings()
    assert (ollama_cfg.backend, ollama_cfg.host, ollama_cfg.model) == (
        "ollama", "http://localhost:11434", "llama3.2"
    )
    assert isinstance(create_backend(ollama_cfg), OllamaBackend)

    lm_default = LLMSettings(backend="lmstudio")
    assert (lm_default.backend, lm_default.host, lm_default.model) == (
        "lmstudio", "http://localhost:1234", ""
    )
    assert isinstance(create_backend(lm_default), LMStudioBackend)

    lm_custom = LLMSettings(backend="lmstudio", model="phi-4-mini", host="http://127.0.0.1:8080")
    assert (lm_custom.host, lm_custom.model) == ("http://127.0.0.1:8080", "phi-4-mini")
