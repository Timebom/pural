import inspect
import logging
import threading
from collections.abc import Callable
from typing import Any

from assistant.audio import play
from assistant.interfaces import TTS

log = logging.getLogger(__name__)


def _accepts_stop_event(fn: Callable[..., Any]) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "stop_event" in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


class Speaker:
    """Speak text one utterance at a time, safe to call from any thread.

    Supports immediate interruption via stop() and swallows synthesis/playback failures
    so a bad utterance never crashes the CLI, background threads, or Web UI server."""

    def __init__(
        self,
        tts: TTS,
        player: Callable[..., Any] = play,
        muted: bool = False,
    ) -> None:
        self._tts = tts
        self._player = player
        self._supports_stop = _accepts_stop_event(player)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._speaking = False
        self._muted = muted

    @property
    def muted(self) -> bool:
        return self._muted

    @muted.setter
    def muted(self, value: bool) -> None:
        self._muted = bool(value)

    @property
    def speaking(self) -> bool:
        return self._speaking

    def stop(self) -> bool:
        """Interrupt active synthesis or playback. Returns True if speech was in progress."""
        was_speaking = self._speaking
        self._stop_event.set()
        return was_speaking

    def say(self, text: str, *, force: bool = False) -> bool:
        """Synthesize and play text. Returns True if finished speaking, False if skipped/stopped/failed."""
        if not text or not text.strip() or (self._muted and not force):
            return False
        with self._lock:  # a timer can't talk over a reply
            if self._muted and not force:
                return False
            self._stop_event.clear()
            self._speaking = True
            try:
                samples, rate = self._tts.synthesize(text)
                if len(samples) == 0 or self._stop_event.is_set():
                    return False
                if self._supports_stop:
                    result = self._player(samples, rate, stop_event=self._stop_event)
                    return True if result is None else bool(result)
                self._player(samples, rate)
                return not self._stop_event.is_set()
            except Exception:
                log.exception("TTS playback failed for %r", text[:80])
                return False
            finally:
                self._speaking = False

    def play_clip(self, samples: Any, rate: int) -> bool:
        """Play a pre-decoded float32 audio clip under the speaker lock (ignores mute)."""
        if len(samples) == 0 or rate <= 0:
            return False
        with self._lock:
            self._stop_event.clear()
            self._speaking = True
            try:
                if self._supports_stop:
                    result = self._player(samples, rate, stop_event=self._stop_event)
                    return True if result is None else bool(result)
                self._player(samples, rate)
                return not self._stop_event.is_set()
            except Exception:
                log.exception("Audio clip playback failed")
                return False
            finally:
                self._speaking = False
