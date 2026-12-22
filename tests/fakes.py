# tests/fakes.py
from assistant.llm.base import LLMResponse


class FakeBackend:
    """An LLMBackend with no model: `route` answers schema-constrained calls, `answer` answers chat."""

    def __init__(self, route='{"intent": "chat", "argument": ""}', answer="Paris.", error=None):
        self.route, self.answer, self.error = route, answer, error
        self.calls: list[tuple[list, dict | None]] = []

    def check(self):
        return None

    def chat(self, messages, tools=None, json_schema=None):
        self.calls.append((messages, json_schema))
        if self.error is not None:
            raise self.error
        return LLMResponse(self.route if json_schema else self.answer)
