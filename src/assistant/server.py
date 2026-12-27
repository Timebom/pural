import asyncio
import logging
import platform
import shutil
import subprocess
import sys
import threading
import wave
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from assistant.config import (
    ConfigError,
    LLMSettings,
    Settings,
    default_config_path,
    default_models_dir,
    merge_settings,
    save_settings,
)
from assistant.controller import AssistantController, AssistantEvent
from assistant.diagnostics import Probes, run_diagnostics
from assistant.llm.base import LLMError
from assistant.llm.factory import list_available_models
from assistant.speaker import Speaker

log = logging.getLogger(__name__)

_HISTORY_LIMIT = 100
_LOCALHOST_ORIGIN_REGEX = (
    r"^(?:https?://(localhost|127\.0\.0\.1)(:\d+)?|"
    r"(?:tauri|https?)://tauri\.localhost|tauri://localhost)$"
)


class ChatRequest(BaseModel):
    text: str
    speak: bool = True


class MuteRequest(BaseModel):
    muted: bool


class WakeRequest(BaseModel):
    enabled: bool


class PronounceRequest(BaseModel):
    word: str
    audio: str = ""


class MusicActionRequest(BaseModel):
    action: str


class TimerCancelRequest(BaseModel):
    which: str = ""


class ItemDeleteRequest(BaseModel):
    id: str = ""


class FileOpenRequest(BaseModel):
    path: str = ""
    action: str = "open"


class ClipboardActionRequest(BaseModel):
    action: str = "copy"
    text: str = ""


class ModelDownloadRequest(BaseModel):
    targets: list[str] = []
    models_dir: str | None = None
    force: bool = False


class DirectoryPickRequest(BaseModel):
    initial_dir: str | None = None


def _pick_directory_native(initial_dir: str | None = None) -> dict[str, Any]:
    """Open an OS-native folder chooser without requiring extra Python/Rust GUI crates."""
    system = platform.system()
    start = Path(initial_dir).expanduser() if initial_dir else default_models_dir()
    if not start.is_dir():
        start = start.parent if start.parent.is_dir() else Path.home()

    try:
        if system == "Linux":
            if shutil.which("zenity"):
                proc = subprocess.run(
                    [
                        "zenity",
                        "--file-selection",
                        "--directory",
                        "--title=Select Pural Models Directory",
                        f"--filename={start}/",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                selected = proc.stdout.strip()
                if proc.returncode == 0 and selected:
                    return {"path": selected, "cancelled": False, "supported": True, "error": None}
                return {"path": None, "cancelled": True, "supported": True, "error": None}
            if shutil.which("kdialog"):
                proc = subprocess.run(
                    [
                        "kdialog",
                        "--getexistingdirectory",
                        str(start),
                        "--title",
                        "Select Pural Models Directory",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                selected = proc.stdout.strip()
                if proc.returncode == 0 and selected:
                    return {"path": selected, "cancelled": False, "supported": True, "error": None}
                return {"path": None, "cancelled": True, "supported": True, "error": None}
            return {
                "path": None,
                "cancelled": False,
                "supported": False,
                "error": "No native folder picker (zenity or kdialog) found; enter the path manually.",
            }

        if system == "Darwin":
            escaped = str(start).replace("\\", "\\\\").replace('"', '\\"')
            script = (
                f'POSIX path of (choose folder with prompt "Select Pural Models Directory" '
                f'default location (POSIX file "{escaped}"))'
            )
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            selected = proc.stdout.strip().rstrip("/")
            if proc.returncode == 0 and selected:
                return {"path": selected, "cancelled": False, "supported": True, "error": None}
            return {"path": None, "cancelled": True, "supported": True, "error": None}

        if system == "Windows":
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$d.Description = 'Select Pural Models Directory'; "
                "$d.SelectedPath = $env:PURAL_PICK_START; "
                "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { "
                "Write-Output $d.SelectedPath }"
            )
            env = dict(**__import__("os").environ, PURAL_PICK_START=str(start))
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
                creationflags=creationflags,
                check=False,
            )
            selected = proc.stdout.strip()
            if proc.returncode == 0 and selected:
                return {"path": selected, "cancelled": False, "supported": True, "error": None}
            return {"path": None, "cancelled": True, "supported": True, "error": None}
    except Exception as e:
        return {"path": None, "cancelled": False, "supported": False, "error": str(e)}

    return {"path": None, "cancelled": False, "supported": False, "error": f"Unsupported OS: {system}"}


_TTS_PREVIEW_ENGINES = ("piper", "phonon", "supertonic", "kokoro")


def resolve_tts_sample_path(engine: str) -> Path | None:
    """Locate the bundled offline voice preview WAV for a TTS engine."""
    key = engine.strip().lower()
    if key not in _TTS_PREVIEW_ENGINES:
        return None
    filename = f"{key}.wav"
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assistant" / "data" / "tts_samples" / filename)
    candidates.append(Path(__file__).resolve().parent / "data" / "tts_samples" / filename)
    return next((c for c in candidates if c.is_file()), None)


def _load_wav_mono_float32(path: Path) -> tuple[Any, int]:
    import numpy as np

    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if width == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {width}")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data.astype(np.float32, copy=False), rate


def _event_to_payload(event: AssistantEvent) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": event.kind, "timestamp": event.timestamp}
    if event.kind == "state":
        payload["state"] = event.state
    else:
        payload["text"] = event.text
    if event.kind == "assistant":
        payload["awaiting_answer"] = event.awaiting_answer
        if event.card is not None:
            payload["card"] = event.card
    return payload


class _WebSocketHub:
    """Thread-safe WebSocket broadcaster bridging sync worker threads to FastAPI's event loop."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def attach_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        with self._lock:
            self._loop = loop

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)

    def broadcast_threadsafe(self, payload: dict[str, Any]) -> None:
        with self._lock:
            loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), loop)
        except RuntimeError:
            pass  # loop shutting down


class _VoiceCapture:
    """Lazy-loaded push-to-talk and wake-word capture (Silero VAD + STT + openWakeWord)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._vad = None
        self._stt = None
        self._loaded_key: tuple[Any, ...] | None = None
        self._detector = None
        self._detector_key: tuple[str, float, float] | None = None

    def _ensure_loaded(self, cfg: Settings):
        resolved = cfg.with_resolved_model_paths()
        key = (
            str(resolved.vad.path),
            resolved.vad.threshold,
            resolved.stt.engine,
            resolved.stt.model,
            str(resolved.stt.download_root),
            resolved.stt.device,
            resolved.stt.compute_type,
            resolved.stt.moonshine.model,
            str(resolved.stt.moonshine.download_root),
        )
        if self._loaded_key == key and self._vad is not None and self._stt is not None:
            return self._vad, self._stt
        from assistant.stt import create_stt
        from assistant.vad import SileroVAD

        old_stt = self._stt
        self._vad = SileroVAD(resolved.vad.path, threshold=resolved.vad.threshold)
        self._stt = create_stt(resolved.stt)
        self._loaded_key = key
        close_fn = getattr(old_stt, "close", None)
        if callable(close_fn):
            close_fn()
        return self._vad, self._stt

    def close(self) -> None:
        with self._lock:
            old_stt = self._stt
            self._stt = None
            self._vad = None
            self._loaded_key = None
            close_fn = getattr(old_stt, "close", None)
            if callable(close_fn):
                close_fn()

    def _ensure_detector(self, cfg: Settings):
        key = (cfg.wake.phrase, cfg.wake.threshold, cfg.wake.cooldown_seconds)
        if self._detector_key == key and self._detector is not None:
            return self._detector
        from assistant.wakeword import WakeWordDetector

        self._detector = WakeWordDetector(
            cfg.wake.phrase, cfg.wake.threshold, cfg.wake.cooldown_seconds
        )
        self._detector_key = key
        return self._detector

    def __call__(self, controller: AssistantController, cfg: Settings) -> str:
        from assistant.runtime import listen_once

        with self._lock:
            vad, stt = self._ensure_loaded(cfg)
            controller.set_state("listening")
            try:
                with controller.recording():
                    return listen_once(
                        vad,
                        stt,
                        device=cfg.audio.input_device,
                        silence_seconds=cfg.vad.answer_silence,
                        wait_seconds=cfg.vad.wait_seconds,
                        max_seconds=cfg.vad.max_seconds,
                        preroll_frames=cfg.vad.preroll_frames,
                    )
            finally:
                controller.set_state("idle")

    def run_wake_turn(
        self,
        controller: AssistantController,
        cfg: Settings,
        stop_event: threading.Event,
    ) -> str:
        from assistant.audio import SAMPLE_RATE, chime, play
        from assistant.runtime import wake_turn

        with self._lock:
            vad, stt = self._ensure_loaded(cfg)
            detector = self._ensure_detector(cfg)

            def on_wake() -> None:
                controller.set_state("listening")
                play(chime(), SAMPLE_RATE)

            try:
                with controller.recording():
                    return wake_turn(
                        detector,
                        vad,
                        stt,
                        on_wake=on_wake,
                        device=cfg.audio.input_device,
                        interrupt=lambda: stop_event.is_set() or controller.pending_announcements(),
                        silence_seconds=cfg.vad.command_silence,
                        wait_seconds=cfg.vad.wait_seconds,
                        max_seconds=cfg.vad.max_seconds,
                        preroll_frames=cfg.vad.preroll_frames,
                    )
            finally:
                controller.set_state("idle")


def _default_controller_factory(cfg: Settings) -> AssistantController:
    resolved = cfg.with_resolved_model_paths()
    speaker: Speaker | None = None
    tts_problem: str | None = None
    try:
        from assistant.tts import create_tts
        speaker = Speaker(create_tts(resolved.tts))
    except Exception as e:
        tts_problem = f"{e}"
        log.warning("TTS unavailable in UI mode (%s); continuing without speech output", e)
    return AssistantController(cfg, speaker=speaker, tts_problem=tts_problem)


def _default_audio_devices() -> list[dict[str, Any]]:
    from assistant.audio import list_devices
    return list_devices()


ControllerFactory = Callable[[Settings], AssistantController]
VoiceCaptureFn = Callable[[AssistantController, Settings], str]
WakeRunnerFn = Callable[[AssistantController, Settings, threading.Event], str]


class _ServerState:
    def __init__(
        self,
        cfg: Settings,
        config_path: Path,
        controller_factory: ControllerFactory,
        voice_capture: VoiceCaptureFn | None,
        wake_runner: WakeRunnerFn | None,
        diagnostic_probes: Probes | None,
        list_models_fn: Callable[[LLMSettings], list[str]],
        list_devices_fn: Callable[[], list[dict[str, Any]]],
    ) -> None:
        self.cfg = cfg
        self.config_path = config_path
        self.controller_factory = controller_factory
        self.voice_capture = voice_capture
        self.wake_runner = wake_runner
        self.diagnostic_probes = diagnostic_probes
        self.list_models_fn = list_models_fn
        self.list_devices_fn = list_devices_fn
        self.hub = _WebSocketHub()
        self.history: deque[dict[str, Any]] = deque(maxlen=_HISTORY_LIMIT)
        self.history_lock = threading.Lock()
        self.listen_lock = threading.Lock()
        self.reload_lock = threading.Lock()
        self.download_lock = threading.Lock()
        self._download_progress_lock = threading.Lock()
        self._download_progress: dict[str, Any] | None = None
        self._wake_lock = threading.Lock()
        self._wake_stop = threading.Event()
        self._wake_thread: threading.Thread | None = None
        self._wake_enabled = False
        self._closing = False
        self.controller: AssistantController = controller_factory(cfg)
        self._unsubscribe = self.controller.subscribe(self.on_event)

    @property
    def wake_enabled(self) -> bool:
        with self._wake_lock:
            return self._wake_enabled

    @property
    def wake_phrase(self) -> str:
        return self.cfg.wake.phrase.replace("_", " ")

    def on_event(self, event: AssistantEvent) -> None:
        payload = _event_to_payload(event)
        if event.kind in ("user", "assistant", "announcement"):
            with self.history_lock:
                self.history.append(payload)
        self.hub.broadcast_threadsafe(payload)

    def get_download_progress(self) -> dict[str, Any] | None:
        with self._download_progress_lock:
            return dict(self._download_progress) if self._download_progress is not None else None

    def set_download_progress(self, payload: dict[str, Any] | None) -> None:
        with self._download_progress_lock:
            self._download_progress = dict(payload) if payload is not None and payload.get("active") else None
        if payload is not None:
            self.hub.broadcast_threadsafe({"type": "download_progress", **payload})

    def snapshot(self) -> dict[str, Any]:
        with self.history_lock:
            items = list(self.history)
        return {
            "type": "snapshot",
            "state": self.controller.state,
            "muted": self.controller.muted,
            "has_speaker": self.controller.has_speaker,
            "tts_problem": self.controller.tts_problem,
            "llm_problem": self.controller.llm_problem,
            "voice_available": self.voice_capture is not None,
            "wake_available": self.wake_runner is not None,
            "wake_enabled": self.wake_enabled,
            "wake_phrase": self.wake_phrase,
            "onboarding_completed": self.cfg.onboarding_completed,
            "download_progress": self.get_download_progress(),
            "history": items,
        }

    def set_wake(self, enabled: bool) -> bool:
        if enabled:
            if self.wake_runner is None:
                raise RuntimeError("Wake-word mode is not available in this session.")
            with self._wake_lock:
                if self._wake_enabled:
                    return True
                self._wake_stop = threading.Event()
                self._wake_enabled = True
                stop_ev = self._wake_stop
                thread = threading.Thread(
                    target=self._run_wake_loop, args=(stop_ev,), name="ui-wake", daemon=True
                )
                self._wake_thread = thread
                # Announce before starting: the loop can send its first messages at once,
                # and clients must hear "wake is on" first.
                self.hub.broadcast_threadsafe({
                    "type": "wake",
                    "enabled": True,
                    "phrase": self.wake_phrase,
                })
                thread.start()
            return True

        thread_to_join: threading.Thread | None = None
        changed = False
        with self._wake_lock:
            changed = self._wake_enabled
            self._wake_enabled = False
            self._wake_stop.set()
            thread_to_join = self._wake_thread
            self._wake_thread = None
        if thread_to_join is not None and thread_to_join is not threading.current_thread():
            thread_to_join.join(timeout=2.0)
        if changed:
            self.hub.broadcast_threadsafe({
                "type": "wake",
                "enabled": False,
                "phrase": self.wake_phrase,
            })
        return False

    def _run_wake_loop(self, stop_event: threading.Event) -> None:
        runner = self.wake_runner
        if runner is None:
            return
        try:
            while not stop_event.is_set() and not self._closing:
                self.controller.flush_announcements()
                if not self.listen_lock.acquire(timeout=0.2):
                    continue
                try:
                    if stop_event.is_set() or self._closing:
                        break
                    transcript = runner(self.controller, self.cfg, stop_event).strip()
                finally:
                    self.listen_lock.release()

                if stop_event.is_set() or self._closing:
                    break
                self.controller.flush_announcements()
                if not transcript:
                    continue

                reply = self.controller.handle_text(transcript, speak=not self.controller.muted)
                while (
                    reply.awaiting_answer
                    and not stop_event.is_set()
                    and not self._closing
                    and self.voice_capture is not None
                ):
                    with self.listen_lock:
                        if stop_event.is_set() or self._closing:
                            break
                        answer = self.voice_capture(self.controller, self.cfg).strip()
                    if not answer:
                        self.controller.cancel()
                        break
                    reply = self.controller.handle_text(answer, speak=not self.controller.muted)
        except Exception as e:
            log.exception("wake-word loop failed")
            with self._wake_lock:
                self._wake_enabled = False
                self._wake_thread = None
            self.hub.broadcast_threadsafe({
                "type": "wake",
                "enabled": False,
                "phrase": self.wake_phrase,
            })
            self.hub.broadcast_threadsafe({"type": "error", "text": f"Wake word stopped: {e}"})

    def reload(self, new_cfg: Settings) -> AssistantController:
        with self.reload_lock:
            was_wake = self.wake_enabled
            if was_wake:
                self.set_wake(False)
            had_speaker = self.controller.has_speaker
            was_muted = self.controller.muted
            new_ctrl = self.controller_factory(new_cfg)
            # Only preserve mute state when the previous controller had an active speaker.
            # If TTS was previously missing (forcing muted=True) and is now loaded, unmute automatically.
            if had_speaker:
                new_ctrl.set_muted(was_muted)
            old_ctrl = self.controller
            old_unsub = self._unsubscribe
            self.cfg = new_cfg
            self.controller = new_ctrl
            self._unsubscribe = new_ctrl.subscribe(self.on_event)
            old_unsub()
            old_ctrl.close()
            if was_wake and self.wake_runner is not None:
                self.set_wake(True)
            self.hub.broadcast_threadsafe({
                "type": "config_updated",
                "state": new_ctrl.state,
                "muted": new_ctrl.muted,
                "has_speaker": new_ctrl.has_speaker,
                "tts_problem": new_ctrl.tts_problem,
                "llm_problem": new_ctrl.llm_problem,
                "wake_enabled": self.wake_enabled,
                "wake_phrase": self.wake_phrase,
                "onboarding_completed": new_cfg.onboarding_completed,
            })
            return new_ctrl

    def listen_and_reply(self, speak: bool = True) -> dict[str, Any]:
        if self.voice_capture is None:
            raise RuntimeError("Voice capture is not available in this session.")
        was_wake = self.wake_enabled
        if was_wake:
            self.set_wake(False)
        if not self.listen_lock.acquire(blocking=False):
            if was_wake and not self._closing:
                self.set_wake(True)
            raise RuntimeError("Already listening.")
        try:
            transcript = self.voice_capture(self.controller, self.cfg).strip()
            self.controller.flush_announcements()
            if not transcript:
                return {"transcript": "", "reply": "", "awaiting_answer": False}
            reply = self.controller.handle_text(transcript, speak=speak)
            return {
                "transcript": transcript,
                "reply": reply.text,
                "awaiting_answer": reply.awaiting_answer,
            }
        finally:
            self.listen_lock.release()
            if was_wake and not self._closing:
                self.set_wake(True)

    def close(self) -> None:
        self._closing = True
        self.set_wake(False)
        self._unsubscribe()
        self.controller.close()
        close_voice = getattr(self.voice_capture, "close", None)
        if callable(close_voice):
            close_voice()


def create_app(
    cfg: Settings,
    *,
    config_path: str | Path | None = None,
    controller_factory: ControllerFactory | None = None,
    voice_capture: VoiceCaptureFn | None = None,
    wake_runner: WakeRunnerFn | None = None,
    enable_default_voice: bool = True,
    diagnostic_probes: Probes | None = None,
    list_models_fn: Callable[[LLMSettings], list[str]] = list_available_models,
    list_devices_fn: Callable[[], list[dict[str, Any]]] = _default_audio_devices,
    static_dir: str | Path | None = None,
) -> FastAPI:
    """Create the localhost FastAPI app exposing REST + WebSocket endpoints for the UI."""
    resolved_config_path = (
        Path(config_path).expanduser() if config_path is not None else default_config_path()
    )
    default_voice = _VoiceCapture() if enable_default_voice else None
    capture = voice_capture if voice_capture is not None else default_voice
    wake = wake_runner if wake_runner is not None else (
        default_voice.run_wake_turn if default_voice is not None else None
    )
    state = _ServerState(
        cfg=cfg,
        config_path=resolved_config_path,
        controller_factory=controller_factory or _default_controller_factory,
        voice_capture=capture,
        wake_runner=wake,
        diagnostic_probes=diagnostic_probes,
        list_models_fn=list_models_fn,
        list_devices_fn=list_devices_fn,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        state.hub.attach_loop(asyncio.get_running_loop())
        try:
            yield
        finally:
            state.hub.attach_loop(None)
            state.close()

    app = FastAPI(title="Pural Assistant Local API", lifespan=lifespan)
    app.state.server = state
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_LOCALHOST_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "state": state.controller.state,
            "muted": state.controller.muted,
            "has_speaker": state.controller.has_speaker,
            "tts_problem": state.controller.tts_problem,
            "llm_problem": state.controller.llm_problem,
            "voice_available": state.voice_capture is not None,
            "wake_available": state.wake_runner is not None,
            "wake_enabled": state.wake_enabled,
            "wake_phrase": state.wake_phrase,
            "onboarding_completed": state.cfg.onboarding_completed,
        }

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        checks = await asyncio.to_thread(
            run_diagnostics,
            state.cfg,
            config_path=state.config_path if state.config_path.exists() else None,
            probes=state.diagnostic_probes,
        )
        summary = {"ok": 0, "warn": 0, "fail": 0, "off": 0}
        for item in checks:
            summary[item.status] += 1
        return {
            "checks": [
                {
                    "group": c.group,
                    "name": c.name,
                    "status": c.status,
                    "detail": c.detail,
                }
                for c in checks
            ],
            "summary": summary,
        }

    @app.get("/api/history")
    async def history() -> dict[str, Any]:
        with state.history_lock:
            return {"history": list(state.history)}

    @app.get("/api/cnn/feedback")
    async def get_cnn_feedback() -> dict[str, Any]:
        fb = state.controller.cnn_feedback
        if fb is None:
            return {
                "enabled": False,
                "max_entries": state.cfg.intent_cnn.feedback_max_entries,
                "count": 0,
                "entries": [],
            }
        items = fb.entries()
        return {
            "enabled": True,
            "max_entries": fb.max_entries,
            "count": len(items),
            "entries": [item.to_dict() for item in items],
        }

    @app.delete("/api/cnn/feedback")
    async def clear_cnn_feedback() -> dict[str, Any]:
        fb = state.controller.cnn_feedback
        if fb is None:
            return {"enabled": False, "cleared": 0}
        return {"enabled": True, "cleared": fb.clear()}

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return {
            "config": state.cfg.model_dump(mode="json"),
            "path": str(state.config_path),
            "default_models_dir": str(default_models_dir()),
            "llm_problem": state.controller.llm_problem,
            "tts_problem": state.controller.tts_problem,
            "has_speaker": state.controller.has_speaker,
        }

    @app.patch("/api/config")
    async def patch_config(patch: dict[str, Any]) -> dict[str, Any]:
        try:
            new_cfg = merge_settings(state.cfg, patch)
        except ConfigError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        try:
            saved = await asyncio.to_thread(save_settings, new_cfg, state.config_path)
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"Could not save settings: {e}") from e
        new_ctrl = await asyncio.to_thread(state.reload, new_cfg)
        return {
            "config": new_cfg.model_dump(mode="json"),
            "path": str(saved),
            "default_models_dir": str(default_models_dir()),
            "llm_problem": new_ctrl.llm_problem,
            "tts_problem": new_ctrl.tts_problem,
            "has_speaker": new_ctrl.has_speaker,
        }

    @app.get("/api/models/status")
    async def models_status(models_dir: str | None = Query(default=None)) -> dict[str, Any]:
        from assistant.downloader import TARGET_SIZE_MB, target_status

        probe_cfg = state.cfg
        if models_dir is not None:
            try:
                probe_cfg = merge_settings(state.cfg, {"models_dir": models_dir})
            except ConfigError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e

        resolved = probe_cfg.with_resolved_model_paths()
        rows = await asyncio.to_thread(target_status, resolved)
        return {
            "models_dir": str(resolved.models_dir),
            "default_models_dir": str(default_models_dir()),
            "exists": resolved.models_dir.is_dir(),
            "targets": [
                {
                    "name": name,
                    "present": present,
                    "detail": detail,
                    "size_mb": TARGET_SIZE_MB.get(name, 0),  # type: ignore[arg-type]
                }
                for name, present, detail in rows
            ],
        }

    @app.get("/api/models/download/status")
    async def models_download_status() -> dict[str, Any]:
        cur = state.get_download_progress()
        return {"active": bool(cur and cur.get("active")), "progress": cur}

    @app.post("/api/models/download")
    async def models_download(req: ModelDownloadRequest) -> dict[str, Any]:
        import inspect
        from assistant.downloader import ALL_TARGETS, DownloadError, DownloadProgress, download_target

        target_cfg = state.cfg
        if req.models_dir is not None:
            try:
                target_cfg = merge_settings(state.cfg, {"models_dir": req.models_dir})
            except ConfigError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e

        requested = [t.strip().lower() for t in req.targets if t.strip()]
        if not requested:
            requested = ["vad", target_cfg.tts.engine, target_cfg.stt.engine]
        deduped: list[str] = []
        for item in requested:
            if item not in ALL_TARGETS:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unknown model target: {item!r} (choose from {', '.join(ALL_TARGETS)})",
                )
            if item not in deduped:
                deduped.append(item)

        def _run_download() -> dict[str, Any]:
            if not state.download_lock.acquire(blocking=False):
                raise RuntimeError("A model download is already in progress.")
            messages: list[str] = []
            accepts_progress = "progress_cb" in inspect.signature(download_target).parameters
            try:
                total_targets = len(deduped)
                for idx, name in enumerate(deduped):
                    def _emit(prog: DownloadProgress, _idx: int = idx, _name: str = name) -> None:
                        data = prog.to_dict()
                        overall = (
                            round(((_idx + (prog.percent / 100.0)) / total_targets) * 100.0, 1)
                            if prog.percent is not None and total_targets > 0
                            else None
                        )
                        state.set_download_progress({
                            **data,
                            "active": True,
                            "targets": deduped,
                            "target_index": _idx,
                            "total_targets": total_targets,
                            "overall_percent": overall,
                        })

                    _emit(
                        DownloadProgress(
                            target=name,
                            phase="downloading",
                            asset=name.upper(),
                            percent=0.0,
                            detail=f"Starting {name}...",
                        )
                    )
                    kwargs: dict[str, Any] = {"force": req.force, "log_fn": lambda _line: None}
                    if accepts_progress:
                        kwargs["progress_cb"] = _emit
                    messages.extend(
                        download_target(
                            name,  # type: ignore[arg-type]
                            target_cfg,
                            **kwargs,
                        )
                    )
                state.set_download_progress({
                    "active": False,
                    "target": deduped[-1],
                    "targets": deduped,
                    "target_index": total_targets - 1,
                    "total_targets": total_targets,
                    "phase": "done",
                    "asset": ", ".join(deduped),
                    "downloaded_bytes": 0,
                    "total_bytes": None,
                    "percent": 100.0,
                    "overall_percent": 100.0,
                    "detail": "Download complete",
                })
            except Exception as exc:
                state.set_download_progress({
                    "active": False,
                    "target": deduped[0] if deduped else "",
                    "targets": deduped,
                    "target_index": 0,
                    "total_targets": len(deduped),
                    "phase": "error",
                    "asset": "",
                    "downloaded_bytes": 0,
                    "total_bytes": None,
                    "percent": None,
                    "overall_percent": None,
                    "detail": str(exc),
                })
                raise
            finally:
                state.download_lock.release()

            # Persist updated models_dir if the caller passed one, then reload TTS/runtime.
            active_cfg = target_cfg
            if req.models_dir is not None and target_cfg.models_dir != state.cfg.models_dir:
                save_settings(target_cfg, state.config_path)
            new_ctrl = state.reload(active_cfg)
            return {
                "ok": True,
                "targets": deduped,
                "models_dir": str(active_cfg.models_dir.expanduser()),
                "messages": messages,
                "muted": new_ctrl.muted,
                "has_speaker": new_ctrl.has_speaker,
                "tts_problem": new_ctrl.tts_problem,
            }

        try:
            return await asyncio.to_thread(_run_download)
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        except DownloadError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

    @app.post("/api/system/pick-directory")
    async def pick_directory(req: DirectoryPickRequest | None = None) -> dict[str, Any]:
        initial = req.initial_dir if req is not None else str(state.cfg.models_dir)
        return await asyncio.to_thread(_pick_directory_native, initial)

    @app.post("/api/tts/preview/{engine}")
    async def preview_tts_voice(engine: str) -> dict[str, Any]:
        key = engine.strip().lower()
        if key not in _TTS_PREVIEW_ENGINES:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown TTS engine {engine!r}; choose from {', '.join(_TTS_PREVIEW_ENGINES)}",
            )
        sample_path = resolve_tts_sample_path(key)
        if sample_path is None:
            raise HTTPException(status_code=404, detail=f"Preview sample missing for {key!r}")

        def _play_sample() -> float:
            samples, rate = _load_wav_mono_float32(sample_path)
            if not state.controller.play_audio_clip(samples, rate):
                raise RuntimeError("Audio playback device unavailable.")
            return round(len(samples) / float(rate), 2) if rate > 0 else 0.0

        try:
            duration = await asyncio.to_thread(_play_sample)
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"Could not play {key} preview: {e}") from e
        return {"played": True, "engine": key, "duration": duration}

    @app.get("/api/llm/models")
    async def llm_models(
        backend: str | None = Query(default=None),
        host: str | None = Query(default=None),
    ) -> dict[str, Any]:
        llm_patch: dict[str, Any] = {}
        if backend is not None:
            llm_patch["backend"] = backend
        if host is not None:
            llm_patch["host"] = host
        try:
            probe_cfg = merge_settings(state.cfg, {"llm": llm_patch}).llm if llm_patch else state.cfg.llm
        except ConfigError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        try:
            models = await asyncio.to_thread(state.list_models_fn, probe_cfg)
            return {
                "backend": probe_cfg.backend,
                "host": probe_cfg.host,
                "models": models,
                "error": None,
            }
        except LLMError as e:
            return {
                "backend": probe_cfg.backend,
                "host": probe_cfg.host,
                "models": [],
                "error": str(e),
            }

    @app.get("/api/audio/devices")
    async def audio_devices() -> dict[str, Any]:
        try:
            devices = await asyncio.to_thread(state.list_devices_fn)
            return {"devices": devices, "error": None}
        except Exception as e:
            return {"devices": [], "error": str(e)}

    @app.post("/api/audio/pronounce")
    async def pronounce_audio(req: PronounceRequest) -> dict[str, Any]:
        word = req.word.strip()
        audio_url = req.audio.strip()
        if not word and not audio_url:
            raise HTTPException(status_code=422, detail="word or audio URL is required")

        def _play_pronunciation() -> str | None:
            if audio_url and state.cfg.tools.online:
                from assistant.tools.dictionary import fetch_pronunciation_audio

                decoded = fetch_pronunciation_audio(audio_url)
                if decoded is not None:
                    samples, rate = decoded
                    if state.controller.play_audio_clip(samples, rate):
                        return "audio"
            if word and state.controller.pronounce_word(word):
                return "tts"
            return None

        source = await asyncio.to_thread(_play_pronunciation)
        if source is None:
            raise HTTPException(status_code=503, detail="Could not play pronunciation audio.")
        return {"played": True, "source": source}

    @app.post("/api/chat")
    async def chat(req: ChatRequest) -> dict[str, Any]:
        text = req.text.strip()
        if not text:
            raise HTTPException(status_code=422, detail="text must not be empty")
        reply = await asyncio.to_thread(state.controller.handle_text, text, speak=req.speak)
        out: dict[str, Any] = {"text": reply.text, "awaiting_answer": reply.awaiting_answer}
        if reply.card is not None:
            out["card"] = reply.card
        return out

    @app.post("/api/mute")
    async def mute(req: MuteRequest) -> dict[str, Any]:
        if not req.muted and not state.controller.has_speaker:
            reason = state.controller.tts_problem or "TTS model not found. Configure Models Directory in Settings."
            await state.hub.broadcast({"type": "error", "text": f"Cannot unmute — {reason}"})
            return {"muted": True, "has_speaker": False, "tts_problem": reason}
        state.controller.set_muted(req.muted)
        await state.hub.broadcast({"type": "mute", "muted": state.controller.muted})
        return {
            "muted": state.controller.muted,
            "has_speaker": state.controller.has_speaker,
            "tts_problem": state.controller.tts_problem,
        }

    @app.post("/api/stop")
    async def stop_speaking() -> dict[str, Any]:
        stopped = state.controller.stop_speaking()
        return {"stopped": stopped, "state": state.controller.state}

    @app.post("/api/cancel")
    async def cancel() -> dict[str, Any]:
        state.controller.cancel()
        return {"ok": True, "state": state.controller.state}

    @app.post("/api/wake")
    async def wake_mode(req: WakeRequest) -> dict[str, Any]:
        try:
            enabled = await asyncio.to_thread(state.set_wake, req.enabled)
            return {"enabled": enabled, "phrase": state.wake_phrase}
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

    @app.post("/api/music/action")
    async def music_action(req: MusicActionRequest) -> dict[str, Any]:
        from assistant.interfaces import Intent

        intent_map = {
            "play": "play_music",
            "pause": "pause_music",
            "next": "next_track",
            "previous": "previous_track",
            "refresh": "now_playing",
        }
        intent_name = intent_map.get(req.action.strip().lower())
        if intent_name is None:
            raise HTTPException(status_code=422, detail=f"unsupported music action: {req.action!r}")

        def _exec() -> dict[str, Any]:
            d = state.controller.runtime.dispatcher
            res = d.run(Intent(intent_name, {}))
            if not res.ok:
                return {"ok": False, "message": res.message, "card": None}
            if intent_name == "now_playing":
                card = res.data.get("card") if isinstance(res.data, dict) else None
                return {"ok": True, "message": res.message, "card": card}
            if intent_name in ("next_track", "previous_track"):
                import time as _time
                _time.sleep(0.15)
            now_res = d.run(Intent("now_playing", {}))
            card = now_res.data.get("card") if isinstance(now_res.data, dict) else None
            if card is not None and intent_name in ("play_music", "pause_music"):
                card = {**card, "status": "paused" if intent_name == "pause_music" else "playing"}
            return {"ok": True, "message": res.message, "card": card}

        return await asyncio.to_thread(_exec)

    @app.post("/api/timer/cancel")
    async def timer_cancel(req: TimerCancelRequest) -> dict[str, Any]:
        from assistant.interfaces import Intent

        def _exec() -> dict[str, Any]:
            d = state.controller.runtime.dispatcher
            slots = {"which": req.which.strip()} if req.which.strip() else {}
            res = d.run(Intent("cancel_timer", slots))
            return {"ok": res.ok, "message": res.message}

        return await asyncio.to_thread(_exec)

    @app.post("/api/reminders/delete")
    async def reminder_delete(req: ItemDeleteRequest) -> dict[str, Any]:
        item_id = req.id.strip()
        if not item_id:
            raise HTTPException(status_code=422, detail="id is required")

        def _exec() -> dict[str, Any]:
            res = state.controller.runtime.reminders.delete_by_id(item_id)
            return {"ok": res.ok, "message": res.message}

        return await asyncio.to_thread(_exec)

    @app.post("/api/notes/delete")
    async def note_delete(req: ItemDeleteRequest) -> dict[str, Any]:
        note_id = req.id.strip()
        if not note_id:
            raise HTTPException(status_code=422, detail="id is required")

        def _exec() -> dict[str, Any]:
            notes = state.controller.runtime.notes
            if notes is None:
                return {"ok": False, "message": "Notes service unavailable."}
            res = notes.delete_by_id(note_id)
            return {"ok": res.ok, "message": res.message}

        return await asyncio.to_thread(_exec)

    @app.post("/api/files/open")
    async def files_open(req: FileOpenRequest) -> dict[str, Any]:
        raw_path = req.path.strip()
        action = req.action.strip().lower()
        if not raw_path:
            raise HTTPException(status_code=422, detail="path is required")
        if action not in ("open", "reveal"):
            raise HTTPException(status_code=422, detail="action must be 'open' or 'reveal'")

        def _exec() -> dict[str, Any]:
            finder = state.controller.runtime.files
            if finder is None:
                return {"ok": False, "message": "File finder unavailable."}
            ok, message = finder.open_target(raw_path, reveal=(action == "reveal"))
            return {"ok": ok, "message": message}

        return await asyncio.to_thread(_exec)

    @app.get("/api/clipboard")
    async def get_clipboard() -> dict[str, Any]:
        def _exec() -> dict[str, Any]:
            clip = state.controller.runtime.clipboard
            if clip is None:
                return {"available": False, "backend": "unavailable", "error": "Clipboard tool unavailable.", "card": None}
            return clip.snapshot()

        return await asyncio.to_thread(_exec)

    @app.post("/api/clipboard")
    async def post_clipboard(req: ClipboardActionRequest) -> dict[str, Any]:
        action = req.action.strip().lower()
        if action not in ("copy", "clear", "save_note"):
            raise HTTPException(
                status_code=422,
                detail="Action must be 'copy', 'clear', or 'save_note'.",
            )

        def _exec() -> dict[str, Any]:
            clip = state.controller.runtime.clipboard
            if clip is None:
                return {"ok": False, "message": "Clipboard tool unavailable.", "card": None}
            if action == "copy":
                text = req.text
                if not text.strip():
                    return {"ok": False, "message": "Nothing to copy.", "card": None}
                res = clip.copy_text({"text": text})
                return {"ok": res.ok, "message": res.message, "card": res.data.get("card")}
            if action == "clear":
                res = clip.clear_clipboard({})
                return {"ok": res.ok, "message": res.message, "card": res.data.get("card")}
            # save_note: prefer explicit text if provided, else read current OS clipboard
            if req.text.strip():
                notes = state.controller.runtime.notes
                if notes is None:
                    return {"ok": False, "message": "Quick Notes unavailable.", "card": None}
                res = notes.take_note({"text": req.text.strip()})
                return {"ok": res.ok, "message": res.message, "card": res.data.get("card")}
            res = clip.clipboard_action({"action": "save_note"})
            return {"ok": res.ok, "message": res.message, "card": res.data.get("card")}

        return await asyncio.to_thread(_exec)

    @app.post("/api/notifications/test")
    async def notifications_test() -> dict[str, Any]:
        from assistant.notifier import send_notification

        sent = await asyncio.to_thread(
            send_notification,
            "Pural · Test Notification",
            "Desktop notifications are active for timers, alarms, and reminders.",
        )
        return {"sent": sent}

    @app.post("/api/voice/listen")
    async def voice_listen(speak: bool = True) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(state.listen_and_reply, speak)
        except RuntimeError as e:
            status_code = 409 if "Already listening" in str(e) else 503
            raise HTTPException(status_code=status_code, detail=str(e)) from e
        except Exception as e:
            log.exception("voice capture failed")
            raise HTTPException(status_code=503, detail=f"Voice capture failed: {e}") from e

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await state.hub.connect(websocket)
        try:
            await websocket.send_json(state.snapshot())
            while True:
                try:
                    msg = await websocket.receive_json()
                except ValueError:
                    await websocket.send_json({"type": "error", "text": "Invalid JSON message."})
                    continue
                if not isinstance(msg, dict):
                    await websocket.send_json({"type": "error", "text": "Message must be a JSON object."})
                    continue

                kind = msg.get("type")
                if kind == "ping":
                    await websocket.send_json({"type": "pong"})
                elif kind == "chat":
                    text = str(msg.get("text", "")).strip()
                    speak = bool(msg.get("speak", True))
                    if text:
                        asyncio.create_task(
                            asyncio.to_thread(state.controller.handle_text, text, speak=speak)
                        )
                elif kind == "mute":
                    want_muted = bool(msg.get("muted", False))
                    if not want_muted and not state.controller.has_speaker:
                        reason = (
                            state.controller.tts_problem
                            or "TTS model not found. Configure Models Directory in Settings."
                        )
                        await websocket.send_json({"type": "error", "text": f"Cannot unmute — {reason}"})
                        await websocket.send_json({"type": "mute", "muted": True})
                    else:
                        state.controller.set_muted(want_muted)
                        await state.hub.broadcast({"type": "mute", "muted": state.controller.muted})
                elif kind == "stop":
                    state.controller.stop_speaking()
                elif kind == "cancel":
                    state.controller.cancel()
                elif kind == "wake":
                    want = bool(msg.get("enabled", False))

                    async def _run_wake_toggle() -> None:
                        try:
                            await asyncio.to_thread(state.set_wake, want)
                        except Exception as e:
                            await websocket.send_json({"type": "error", "text": str(e)})

                    asyncio.create_task(_run_wake_toggle())
                elif kind == "listen":
                    speak = bool(msg.get("speak", True))

                    async def _run_listen() -> None:
                        try:
                            await asyncio.to_thread(state.listen_and_reply, speak)
                        except Exception as e:
                            await state.hub.broadcast({"type": "error", "text": str(e)})

                    asyncio.create_task(_run_listen())
                else:
                    await websocket.send_json({"type": "error", "text": f"Unknown command: {kind!r}"})
        except WebSocketDisconnect:
            pass
        finally:
            state.hub.disconnect(websocket)

    if static_dir is not None:
        dist = Path(static_dir)
        if dist.is_dir():
            app.mount("/", StaticFiles(directory=dist, html=True), name="ui")

    return app


def _default_static_dir() -> Path | None:
    """Locate the built Svelte UI bundle in source checkouts or PyInstaller bundles."""
    meipass = getattr(sys, "_MEIPASS", None)
    candidates = []
    if meipass:
        candidates.append(Path(meipass) / "ui" / "dist")
    candidates.append(Path(__file__).resolve().parents[2] / "ui" / "dist")
    return next((c for c in candidates if c.is_dir()), None)


def run_server(
    cfg: Settings,
    *,
    config_path: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    static_dir: str | Path | None = None,
) -> None:
    """Start the localhost Uvicorn server."""
    import uvicorn

    if static_dir is None:
        static_dir = _default_static_dir()
    app = create_app(cfg, config_path=config_path, static_dir=static_dir)
    print(f"Pural API listening on http://{host}:{port} (Ctrl+C to quit)")
    uvicorn.run(app, host=host, port=port, log_level="warning")
