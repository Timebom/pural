import inspect
import logging
import queue
import re
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

from assistant.audio import play
from assistant.interfaces import TTS

log = logging.getLogger(__name__)

_ABBREVIATIONS = frozenset({
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc",
    "eg", "ie", "e.g", "i.e", "u.s", "u.k", "a.m", "p.m", "no", "fig",
})
_SENTENCE_BOUNDARY_RE = re.compile(r'([.!?]+["\')\]]*)(\s+)')
_PARAGRAPH_BREAK_RE = re.compile(r"\n\s*\n")
_LINE_BREAK_RE = re.compile(r"\r?\n+")
_CLAUSE_BREAK_RE = re.compile(r"([,;:]|\s+[—–-]\s+)(\s*)")
_MD_STRIP_RE = re.compile(r"[`*_~#]+")
_BULLET_PREFIX_RE = re.compile(r"^\s*[-*•]\s+", re.MULTILINE)


def clean_for_tts(text: str) -> str:
    """Strip stray markdown formatting so TTS reads streamed LLM output naturally."""
    cleaned = _BULLET_PREFIX_RE.sub("", text)
    cleaned = _MD_STRIP_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class SentenceBuffer:
    """Incrementally splits streamed LLM tokens into speakable sentences.

    For the very first chunk (`eager_first=True`), flushes at the first natural clause
    boundary (comma/semicolon/colon/dash/newline or sentence end) once >= `first_min_chars`
    so neural TTS engines (Kokoro/Supertonic) start speaking in ~0.3s while the rest of
    the LLM response is still streaming. Subsequent chunks use full sentence boundaries
    for smooth prosody.
    """

    def __init__(
        self,
        *,
        max_chars: int = 140,
        eager_first: bool = True,
        first_min_chars: int = 18,
    ) -> None:
        self._buf = ""
        self._max_chars = max_chars
        self._eager_first = eager_first
        self._first_min_chars = first_min_chars
        self._emitted = 0

    def _emit_chunk(self, raw: str, ready: list[str]) -> None:
        cleaned = clean_for_tts(raw)
        if cleaned:
            ready.append(cleaned)
            self._emitted += 1

    def feed(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buf += delta
        ready: list[str] = []

        while True:
            # 1. Paragraph break always flushes what came before it.
            para = _PARAGRAPH_BREAK_RE.search(self._buf)
            if para is not None:
                chunk = self._buf[: para.start()]
                self._buf = self._buf[para.end() :]
                self._emit_chunk(chunk, ready)
                continue

            # 2. Standard sentence-ending punctuation followed by whitespace.
            split_at: int | None = None
            for m in _SENTENCE_BOUNDARY_RE.finditer(self._buf):
                end_idx = m.end(1)
                candidate = self._buf[:end_idx].strip()
                if not candidate:
                    continue
                punct = m.group(1)
                if punct.startswith(".") and self._is_abbreviation_or_decimal(candidate):
                    continue
                split_at = m.end()
                break

            if split_at is not None:
                chunk = self._buf[:split_at]
                self._buf = self._buf[split_at:]
                self._emit_chunk(chunk, ready)
                continue

            # 3. Single newline when a full line/bullet (>= 20 chars) has completed.
            nl = _LINE_BREAK_RE.search(self._buf)
            if nl is not None and len(self._buf[: nl.start()].strip()) >= 20:
                chunk = self._buf[: nl.start()]
                self._buf = self._buf[nl.end() :]
                self._emit_chunk(chunk, ready)
                continue

            # 4. Eager first-chunk clause flush so TTS starts speaking while text still streams.
            if self._eager_first and self._emitted == 0 and len(self._buf.strip()) >= self._first_min_chars:
                first_clause_end: int | None = None
                for m in _CLAUSE_BREAK_RE.finditer(self._buf):
                    prefix = self._buf[: m.end()].strip()
                    # Ensure delimiter is followed by whitespace (avoid splitting numbers like "1,000")
                    if m.group(1) in (",", ";", ":") and not m.group(2):
                        continue
                    if len(prefix) >= self._first_min_chars:
                        first_clause_end = m.end()
                        break
                if first_clause_end is not None:
                    chunk = self._buf[:first_clause_end]
                    self._buf = self._buf[first_clause_end:]
                    self._emit_chunk(chunk, ready)
                    continue

            # 5. Safety valve for long unpunctuated runs: break at a clause boundary.
            if len(self._buf) >= self._max_chars:
                clause_end: int | None = None
                for m in _CLAUSE_BREAK_RE.finditer(self._buf):
                    if m.group(1) in (",", ";", ":") and not m.group(2):
                        continue
                    if m.end() >= 36:
                        clause_end = m.end()
                if clause_end is not None:
                    chunk = self._buf[:clause_end]
                    self._buf = self._buf[clause_end:]
                    self._emit_chunk(chunk, ready)
                    continue
            break

        return ready

    def flush(self) -> str | None:
        tail = clean_for_tts(self._buf)
        self._buf = ""
        if tail:
            self._emitted += 1
        return tail or None

    @staticmethod
    def _is_abbreviation_or_decimal(candidate: str) -> bool:
        stripped = candidate.rstrip("\"' )]")
        if not stripped.endswith("."):
            return False
        token = stripped.rsplit(None, 1)[-1]
        core = token.rstrip(".").lower()
        if core in _ABBREVIATIONS:
            return True
        # Single uppercase initial like "J." or numbered list "1."
        if len(core) == 1 and (core.isalpha() or core.isdigit()):
            return True
        return False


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

    def say_stream(
        self,
        sentences: Iterable[str],
        *,
        force: bool = False,
        on_start: Callable[[], None] | None = None,
    ) -> bool:
        """Synthesize and play sentences as they arrive, pipelining synthesis of the next
        sentence while the current one plays. Interruptible via stop()."""
        if self._muted and not force:
            for _ in sentences:
                pass
            return False

        with self._lock:
            if self._muted and not force:
                for _ in sentences:
                    pass
                return False
            self._stop_event.clear()
            self._speaking = True
            audio_q: queue.Queue[tuple[Any, int] | None] = queue.Queue(maxsize=2)
            started_notified = False
            played_any = False

            def _put_or_abort(item: tuple[Any, int] | None) -> bool:
                while not self._stop_event.is_set():
                    try:
                        audio_q.put(item, timeout=0.05)
                        return True
                    except queue.Full:
                        continue
                return False

            def _synth_worker() -> None:
                idx = 0
                try:
                    for raw in sentences:
                        if self._stop_event.is_set():
                            break
                        text = raw.strip()
                        if not text:
                            continue
                        idx += 1
                        t0 = time.perf_counter()
                        try:
                            samples, rate = self._tts.synthesize(text)
                        except Exception:
                            log.exception("TTS synthesis failed for streamed chunk %r", text[:80])
                            continue
                        log.info(
                            "stream TTS chunk #%d synthesized in %.2fs (%d chars): %r",
                            idx,
                            time.perf_counter() - t0,
                            len(text),
                            text[:60],
                        )
                        if self._stop_event.is_set():
                            break
                        if len(samples) == 0:
                            continue
                        if not _put_or_abort((samples, rate)):
                            break
                finally:
                    # Always unblock the playback consumer with a sentinel.
                    while True:
                        try:
                            audio_q.put(None, timeout=0.05)
                            break
                        except queue.Full:
                            try:
                                audio_q.get_nowait()
                            except queue.Empty:
                                pass

            worker = threading.Thread(target=_synth_worker, name="tts-stream-synth", daemon=True)
            worker.start()
            try:
                while True:
                    if self._stop_event.is_set():
                        return False
                    try:
                        item = audio_q.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    if item is None:
                        return played_any and not self._stop_event.is_set()
                    samples, rate = item
                    if self._stop_event.is_set():
                        return False
                    if not started_notified:
                        started_notified = True
                        if on_start is not None:
                            try:
                                on_start()
                            except Exception:
                                log.exception("say_stream on_start callback failed")
                    played_any = True
                    try:
                        if self._supports_stop:
                            res = self._player(samples, rate, stop_event=self._stop_event)
                            if res is False or self._stop_event.is_set():
                                return False
                        else:
                            self._player(samples, rate)
                            if self._stop_event.is_set():
                                return False
                    except Exception:
                        log.exception("TTS streamed playback failed")
                        return False
            finally:
                self._stop_event.set()
                worker.join(timeout=2.0)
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
