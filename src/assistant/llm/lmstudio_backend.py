import json
from collections.abc import Iterator
from typing import Any

import httpx

from assistant.llm.base import LLMError, LLMResponse, Message, ToolCall, ToolSpec

_UNREACHABLE = (OSError, httpx.HTTPError)  # server down, DNS, timeout, refused...


def _base_url(host: str) -> str:
    """Normalize a host URL so both http://localhost:1234 and .../v1 work."""
    cleaned = host.rstrip("/")
    return cleaned if cleaned.endswith("/v1") else f"{cleaned}/v1"


def _to_openai_tool(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
        },
    }


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text.strip() or f"HTTP {response.status_code}"
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])
    if isinstance(err, str) and err:
        return err
    return f"HTTP {response.status_code}"


def _parse_tool_calls(raw_calls: Any) -> tuple[ToolCall, ...]:
    if not isinstance(raw_calls, list):
        return ()
    parsed: list[ToolCall] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        fn = item.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
            continue
        raw_args = fn.get("arguments", {})
        if isinstance(raw_args, str):
            if not raw_args.strip():
                args: dict[str, Any] = {}
            else:
                try:
                    loaded = json.loads(raw_args)
                except json.JSONDecodeError as e:
                    raise LLMError(f"LM Studio returned invalid tool arguments: {e}") from e
                if not isinstance(loaded, dict):
                    raise LLMError("LM Studio returned non-object tool arguments")
                args = loaded
        elif isinstance(raw_args, dict):
            args = dict(raw_args)
        else:
            args = {}
        parsed.append(ToolCall(fn["name"], args))
    return tuple(parsed)


class LMStudioBackend:
    """Satisfies LLMBackend by talking to LM Studio's OpenAI-compatible localhost API."""

    def __init__(
        self,
        model: str = "",
        host: str = "http://localhost:1234",
        temperature: float = 0.0,
        max_tokens: int = 150,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._model = model
        self._host = host
        self._base_url = _base_url(host)
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._client = client or httpx.Client(timeout=timeout)

    @property
    def model(self) -> str:
        return self._model

    def list_models(self) -> list[str]:
        """Return model identifiers exposed by LM Studio's /v1/models endpoint."""
        try:
            response = self._client.get(f"{self._base_url}/models")
        except _UNREACHABLE as e:
            raise LLMError(f"can't reach LM Studio at {self._host}. Is the local server running?") from e

        if response.is_error:
            raise LLMError(f"LM Studio error ({response.status_code}): {_error_detail(response)}")

        try:
            body = response.json()
        except ValueError as e:
            raise LLMError("LM Studio returned an unexpected response from /v1/models.") from e

        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise LLMError("LM Studio returned an unexpected response from /v1/models.")

        return [
            item["id"]
            for item in data
            if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]
        ]

    def check(self) -> str | None:
        try:
            models = self.list_models()
        except LLMError as e:
            return str(e)

        if not models:
            return "no model loaded in LM Studio. Load a model and start the local server."

        if self._model:
            if self._model not in models:
                available = ", ".join(models[:5])
                return f"model '{self._model}' not found in LM Studio. Available: {available}"
        else:
            # Prefer a chat model over an embedding model when auto-selecting.
            self._model = next((m for m in models if "embed" not in m.lower()), models[0])
        return None

    def chat(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": False,
        }
        if self._model:
            payload["model"] = self._model
        if tools:
            payload["tools"] = [_to_openai_tool(t) for t in tools]
        if json_schema is not None:
            schema = dict(json_schema)
            if schema.get("type") == "object" and "additionalProperties" not in schema:
                schema["additionalProperties"] = False
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "strict": True,
                    "schema": schema,
                },
            }

        try:
            response = self._client.post(f"{self._base_url}/chat/completions", json=payload)
        except _UNREACHABLE as e:
            raise LLMError(str(e)) from e

        if response.is_error:
            raise LLMError(f"LM Studio error ({response.status_code}): {_error_detail(response)}")

        try:
            body = response.json()
        except ValueError as e:
            raise LLMError("LM Studio returned invalid JSON") from e

        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError("LM Studio returned an unexpected response")

        msg = choices[0].get("message")
        if not isinstance(msg, dict):
            raise LLMError("LM Studio returned an unexpected response")

        content = msg.get("content")
        text = content.strip() if isinstance(content, str) else ""
        calls = _parse_tool_calls(msg.get("tool_calls"))
        return LLMResponse(text, calls)

    def chat_stream(self, messages: list[Message]) -> Iterator[str]:
        """Stream text deltas via LM Studio's OpenAI-compatible SSE endpoint."""
        payload: dict[str, Any] = {
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": True,
        }
        if self._model:
            payload["model"] = self._model

        try:
            with self._client.stream(
                "POST", f"{self._base_url}/chat/completions", json=payload
            ) as response:
                if response.is_error:
                    response.read()
                    raise LLMError(
                        f"LM Studio error ({response.status_code}): {_error_detail(response)}"
                    )
                for raw_line in response.iter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        if data_str == "[DONE]":
                            break
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except ValueError:
                        continue
                    choices = chunk.get("choices") if isinstance(chunk, dict) else None
                    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                        continue
                    delta = choices[0].get("delta")
                    if isinstance(delta, dict):
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            yield content
        except _UNREACHABLE as e:
            raise LLMError(str(e)) from e
