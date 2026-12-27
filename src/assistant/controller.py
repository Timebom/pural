import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

from assistant.announcer import Announcer, AudioGate
from assistant.config import Settings
from assistant.core.conversation import Conversation, Reply
from assistant.core.rules import build_default_engine
from assistant.interfaces import IntentEngine
from assistant.notifier import notification_title_for, send_notification
from assistant.runtime import ToolRuntime, build_runtime
from assistant.speaker import SentenceBuffer, Speaker

log = logging.getLogger(__name__)

AssistantState = Literal["idle", "listening", "transcribing", "thinking", "speaking"]
EventKind = Literal["state", "user", "assistant", "assistant_delta", "announcement", "error"]


@dataclass(frozen=True)
class AssistantEvent:
    """Structured event emitted by AssistantController for CLI or Web UI subscribers."""

    kind: EventKind
    text: str = ""
    state: AssistantState | None = None
    awaiting_answer: bool = False
    card: dict[str, Any] | None = None
    timestamp: float = field(default_factory=time.time)


EventListener = Callable[[AssistantEvent], None]


def _warm_backend(backend) -> None:
    """Send a tiny background request so Ollama/LM Studio loads weights before the first utterance."""
    from assistant.llm.base import LLMError, Message
    try:
        backend.chat([Message("user", "ok")])
    except (LLMError, Exception) as e:
        log.debug("LLM warmup skipped: %s", e)


def _make_clipboard_transform(backend) -> Callable[[str, str], str]:
    from assistant.llm.base import Message

    def _transform(instruction: str, clip_text: str) -> str:
        messages = [
            Message(
                "system",
                "You are Pural's local Clipboard Assistant. Follow the user's instruction on the "
                "provided clipboard content concisely in plain text with no unnecessary preamble.",
            ),
            Message("user", f"{instruction}\n\n---\n{clip_text}"),
        ]
        response = backend.chat(messages)
        return response.text if hasattr(response, "text") else str(response)

    return _transform


def _build_engine(
    cfg: Settings,
    rules: IntentEngine,
    *,
    warm_llm: bool = True,
    cnn_feedback=None,
) -> tuple[IntentEngine, str | None, Any]:
    """Build the intent engine from settings. Returns (engine, llm_problem_or_None, llm_backend_or_None)."""
    from assistant.core.chain import ChainEngine

    engines: list[IntentEngine] = [rules]

    if cfg.intent_cnn.enabled:
        from assistant.core.cnn_engine import TinyCNNEngine, resolve_model_path

        cnn_path = resolve_model_path(cfg.intent_cnn.path)
        if cnn_path.is_file():
            try:
                engines.append(
                    TinyCNNEngine.from_file(
                        cnn_path,
                        threshold=cfg.intent_cnn.threshold,
                        feedback=cnn_feedback,
                    )
                )
            except Exception as e:
                log.warning("Intent CNN unavailable (%s); continuing without it", e)
        else:
            log.warning("Intent CNN model not found at %s; continuing without it", cnn_path)

    llm_problem: str | None = None
    active_backend = None
    if cfg.llm.enabled:
        from assistant.core.llm_engine import LLMEngine
        from assistant.llm.factory import create_backend

        backend = create_backend(cfg.llm)
        problem = backend.check()
        if problem:
            llm_problem = problem
        else:
            active_backend = backend
            if warm_llm:
                threading.Thread(target=_warm_backend, args=(backend,), name="llm-warmup", daemon=True).start()
            engines.append(LLMEngine(backend, cfg.llm.history_turns))

    if len(engines) == 1:
        return rules, llm_problem, active_backend
    return ChainEngine(*engines), llm_problem, active_backend


class AssistantController:
    """UI-agnostic session controller shared by the CLI and Web/Desktop UI.

    Owns Conversation, ToolRuntime, AudioGate/Announcer, optional Speaker, and emits
    structured AssistantEvents whenever state, turns, or background announcements happen."""

    def __init__(
        self,
        cfg: Settings,
        speaker: Speaker | None = None,
        engine: IntentEngine | None = None,
        command_engine: IntentEngine | None = None,
        runtime_factory: Callable[[Callable[[str], None], Settings], ToolRuntime] | None = None,
        tts_problem: str | None = None,
        notifier: Callable[[str, str], bool] | None = None,
    ) -> None:
        self._cfg = cfg
        self._speaker = speaker
        self._tts_problem = tts_problem
        self._notifier = notifier
        self._state: AssistantState = "idle"
        self._state_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._listeners_lock = threading.Lock()
        self._listeners: list[EventListener] = []
        self._closed = False

        self._announcer = Announcer()
        self._gate = AudioGate(self._speak_announcement, self._announcer)

        self._cnn_feedback = None
        if cfg.intent_cnn.enabled and cfg.intent_cnn.feedback_enabled:
            from assistant.core.cnn_engine import SessionFeedbackLog

            self._cnn_feedback = SessionFeedbackLog(max_entries=cfg.intent_cnn.feedback_max_entries)

        rules = command_engine or build_default_engine()
        llm_backend = None
        if engine is None:
            engine, self._llm_problem, llm_backend = _build_engine(
                cfg, rules, cnn_feedback=self._cnn_feedback
            )
        else:
            self._llm_problem = None

        llm_transform = _make_clipboard_transform(llm_backend) if llm_backend is not None else None
        if runtime_factory is not None:
            self._runtime = runtime_factory(self._gate.deliver, cfg)
        else:
            self._runtime = build_runtime(
                self._gate.deliver, cfg.tools, llm_transform=llm_transform
            )

        self._conversation = Conversation(engine, self._runtime.dispatcher, command_engine=rules)

    @property
    def cfg(self) -> Settings:
        return self._cfg

    @property
    def state(self) -> AssistantState:
        with self._state_lock:
            return self._state

    @property
    def llm_problem(self) -> str | None:
        return self._llm_problem

    @property
    def cnn_feedback(self):
        return self._cnn_feedback

    @property
    def runtime(self) -> ToolRuntime:
        return self._runtime

    @property
    def has_speaker(self) -> bool:
        return self._speaker is not None

    @property
    def tts_problem(self) -> str | None:
        return self._tts_problem

    @property
    def muted(self) -> bool:
        return self._speaker.muted if self._speaker is not None else True

    def set_muted(self, muted: bool) -> None:
        if self._speaker is not None:
            self._speaker.muted = muted

    def subscribe(self, listener: EventListener) -> Callable[[], None]:
        """Register an event listener. Returns an unsubscribe callable."""
        with self._listeners_lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._listeners_lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def _emit(self, event: AssistantEvent) -> None:
        with self._listeners_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                log.exception("assistant event listener failed")

    def set_state(self, state: AssistantState) -> None:
        with self._state_lock:
            if self._state == state:
                return
            self._state = state
        self._emit(AssistantEvent(kind="state", state=state))

    def _speak(self, text: str) -> None:
        if self._speaker is None or self._speaker.muted or not text.strip():
            self.set_state("idle")
            return
        self.set_state("speaking")
        try:
            self._speaker.say(text)
        finally:
            self.set_state("idle")

    def _speak_announcement(self, message: str) -> None:
        self._emit(AssistantEvent(kind="announcement", text=message))
        if self._cfg.notifications.enabled and message.strip():
            title = notification_title_for(message)
            notify_fn = self._notifier or send_notification
            threading.Thread(
                target=notify_fn,
                args=(title, message),
                name="desktop-notify",
                daemon=True,
            ).start()
        self._speak(message)

    def pending_announcements(self) -> bool:
        return self._announcer.pending()

    def flush_announcements(self) -> list[str]:
        """Deliver every queued background announcement in order."""
        messages = self._announcer.drain()
        for message in messages:
            self._speak_announcement(message)
        return messages

    @contextmanager
    def recording(self) -> Iterator[None]:
        """Hold the AudioGate while the mic stream is open so announcements queue safely."""
        with self._gate.recording():
            yield

    def handle_text(self, text: str, *, speak: bool = True) -> Reply:
        """Process one user utterance, emit events, stream LLM + sentence-by-sentence TTS
        when applicable, and run any after-hook."""
        with self._turn_lock:
            self._emit(AssistantEvent(kind="user", text=text))
            self.set_state("thinking")

            sentence_buf = SentenceBuffer()
            sentence_q: queue.Queue[str | None] = queue.Queue()
            speech_thread: threading.Thread | None = None
            streamed_any = False
            can_speak = (
                speak
                and self._speaker is not None
                and not self._speaker.muted
            )

            def _ensure_speech_thread() -> None:
                nonlocal speech_thread
                if speech_thread is not None or not can_speak or self._speaker is None:
                    return
                speaker = self._speaker

                def _iter_sentences() -> Iterator[str]:
                    while True:
                        item = sentence_q.get()
                        if item is None:
                            break
                        yield item

                speech_thread = threading.Thread(
                    target=speaker.say_stream,
                    args=(_iter_sentences(),),
                    kwargs={"on_start": lambda: self.set_state("speaking")},
                    name="stream-tts",
                    daemon=True,
                )
                speech_thread.start()

            def _on_token(delta: str) -> None:
                nonlocal streamed_any
                if not delta:
                    return
                if not streamed_any:
                    streamed_any = True
                    if can_speak:
                        _ensure_speech_thread()
                self._emit(AssistantEvent(kind="assistant_delta", text=delta))
                for sentence in sentence_buf.feed(delta):
                    if can_speak:
                        _ensure_speech_thread()
                        log.info("stream TTS queued chunk: %r", sentence[:60])
                        sentence_q.put(sentence)

            try:
                reply = self._conversation.respond(text, on_token=_on_token)
            except Exception as e:
                log.exception("conversation failed for %r", text)
                if speech_thread is not None:
                    sentence_q.put(None)
                    speech_thread.join(timeout=2.0)
                self.set_state("idle")
                self._emit(AssistantEvent(kind="error", text=str(e)))
                return Reply("Sorry, something went wrong.")

            if streamed_any:
                tail = sentence_buf.flush()
                if tail and can_speak:
                    _ensure_speech_thread()
                    sentence_q.put(tail)
                if speech_thread is not None:
                    sentence_q.put(None)
                self._emit(
                    AssistantEvent(
                        kind="assistant",
                        text=reply.text,
                        awaiting_answer=reply.awaiting_answer,
                        card=reply.card,
                    )
                )
                if speech_thread is not None:
                    speech_thread.join()
                self.set_state("idle")
            else:
                self._emit(
                    AssistantEvent(
                        kind="assistant",
                        text=reply.text,
                        awaiting_answer=reply.awaiting_answer,
                        card=reply.card,
                    )
                )
                if speak:
                    self._speak(reply.text)
                else:
                    self.set_state("idle")

            if reply.after is not None:
                reply.after()
            return reply

    def stop_speaking(self) -> bool:
        """Interrupt active TTS playback immediately. Returns True if speech was active."""
        if self._speaker is None:
            return False
        return self._speaker.stop()

    def play_audio_clip(self, samples, rate: int) -> bool:
        """Play a pre-decoded float32 audio clip (e.g. dictionary pronunciation)."""
        if self._speaker is not None:
            return self._speaker.play_clip(samples, rate)
        from assistant.audio import play
        try:
            return bool(play(samples, rate))
        except Exception:
            log.exception("audio clip playback failed")
            return False

    def pronounce_word(self, word: str) -> bool:
        """Pronounce a single word via local TTS (ignores mute since user explicitly clicked play)."""
        if self._speaker is None or not word.strip():
            return False
        return self._speaker.say(word.strip(), force=True)

    def cancel(self) -> None:
        self.stop_speaking()
        self._conversation.cancel()
        self.set_state("idle")

    def close(self) -> list[str]:
        """Stop speech, timers, and reminder threads cleanly. Returns any unspoken queued announcements."""
        if self._closed:
            return []
        self._closed = True
        self.stop_speaking()
        self._conversation.cancel()
        if self._cnn_feedback is not None:
            self._cnn_feedback.clear()
        self._runtime.close()
        self.set_state("idle")
        return self._announcer.drain()
