import logging
import threading
from collections.abc import Callable

import numpy as np

from assistant.audio import play
from assistant.interfaces import TTS

log = logging.getLogger(__name__)


class Speaker:
    """Speak text one utterance at a time, safe to call from any thread.

    A synthesis or playback failure is logged and swallowed so a bad utterance never
    crashes the main loop, a background reminder thread, or a web UI server."""

    def __init__(
        self,
        tts: TTS,
        player: Callable[[np.ndarray, int], None] = play,
        muted: bool = False,
    ) -> None:
        self._tts = tts
        self._player = player
        self._lock = threading.Lock()
        self._muted = muted

    @property
    def muted(self) -> bool:
        return self._muted

    @muted.setter
    def muted(self, value: bool) -> None:
        self._muted = bool(value)

    def say(self, text: str) -> bool:
        """Synthesize and play text. Returns True if spoken, False if skipped or failed."""
        if not text or not text.strip() or self._muted:
            return False
        with self._lock:  # a timer can't talk over a reply
            if self._muted:
                return False
            try:
                samples, rate = self._tts.synthesize(text)
                if len(samples) == 0:
                    return False
                self._player(samples, rate)
                return True
            except Exception:
                log.exception("TTS playback failed for %r", text[:80])
                return False
