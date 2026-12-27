from collections.abc import Callable

from assistant.interfaces import Intent, IntentEngine


class ChainEngine:
    """Tries each engine in order; the first one that understands wins."""

    def __init__(self, *engines: IntentEngine) -> None:
        self._engines = engines

    def parse(self, text: str) -> Intent | None:
        for engine in self._engines:
            intent = engine.parse(text)
            if intent is not None:
                return intent
        return None

    def parse_stream(
        self,
        text: str,
        on_token: Callable[[str], None] | None = None,
    ) -> Intent | None:
        for engine in self._engines:
            stream_fn = getattr(engine, "parse_stream", None) if on_token is not None else None
            intent = stream_fn(text, on_token) if callable(stream_fn) else engine.parse(text)
            if intent is not None:
                return intent
        return None
