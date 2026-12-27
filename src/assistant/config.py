import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


class ConfigError(Exception):
    """Settings file missing, unreadable, or invalid."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid") # a typo is a key is an error, not ignored


class AudioSettings(_Section):
    input_device: int | None = None # None = system default mic

class VADSettings(_Section):
    path: Path = Path("models/vad/silero_vad.onnx")
    threshold: float = Field(0.5, ge=0, le=1)
    command_silence: float = Field(0.8, gt=0) # quiet that ends a command
    answer_silence: float = Field(1.2, gt=0) # quiet that ends a answer
    wait_seconds: float = Field(5.0, gt=0) # give up if nobody speaks
    max_seconds: float = Field(15.0, gt=0) # hard cap on on utterance
    preroll_frames: int = Field(4, gt=0) # 80ms frames kept before speech


class WakeSettings(_Section):
    phrase: str = "hey_jarvis"
    threshold: float = Field(0.5, ge=0, le=1)
    cooldown_seconds: float = Field(2.0, ge=0)


class MoonshineSettings(_Section):
    model: Literal[
        "tiny", "base", "tiny_streaming", "base_streaming", "small_streaming", "medium_streaming"
    ] = "base"
    download_root: Path = Path("models/moonshine")


class STTSettings(_Section):
    engine: Literal["whisper", "moonshine"] = "whisper"
    moonshine: MoonshineSettings = Field(default_factory=MoonshineSettings)
    model: str = "base.en"
    download_root: Path = Path("models/whisper")
    device: str = "cpu"
    compute_type: str = "int8"


class PhononSettings(_Section):
    model: str = ""  # empty = ptts.DEFAULT_MODEL (auto-downloads from HF Hub); or hf://... / local dir
    voice: str = "Zoey"  # Zoey
    quant: str = "q8"


class SupertonicSettings(_Section):
    model_dir: str = "models/tts/supertonic"
    voice: str = "F1"
    speed: float = Field(1.05, gt=0)
    steps: int = Field(8, ge=1) # more = slower but cleaner
    lang: str = "en"


class KokoroSettings(_Section):
    model: Path = Path("models/tts/kokoro/kokoro-v1.0.onnx")
    voices: Path = Path("models/tts/kokoro/voices-v1.0.bin")
    voice: str = "af_heart" # bf_emma etc
    speed: float = Field(1.0, gt=0)
    lang: str = "en-us" # "en-gb" for the British voices


class TTSSettings(_Section):
    engine: Literal["piper", "phonon", "supertonic", "kokoro"] = "piper"
    path: Path = Path("models/tts/en_GB-alba-medium.onnx") # Piper voice
    phonon: PhononSettings = Field(default_factory=PhononSettings)
    supertonic: SupertonicSettings = Field(default_factory=SupertonicSettings)
    kokoro: KokoroSettings = Field(default_factory=KokoroSettings)


class IntentCNNSettings(_Section):
    enabled: bool = True
    path: Path | None = None            # None = bundled src/assistant/data/intent_cnn.npz
    threshold: float = Field(0.75, ge=0, le=1)
    feedback_enabled: bool = False      # opt-in RAM-only session log for developers/testers
    feedback_max_entries: int = Field(200, ge=10, le=2000)


class LLMSettings(_Section):
    enabled: bool = False # Mode A (rules only) unless turned on
    backend: Literal["ollama", "lmstudio"] = "ollama"
    model: str = "llama3.2"
    host: str = "http://localhost:11434"
    temperature: float = Field(0.0, ge=0, le=2) # 0 = repeatable routing
    max_tokens: int = Field(150, gt=0)
    keep_alive: str = "30m"
    timeout: float = Field(60.0, gt=0)
    history_turns: int = Field(4, ge=0)

    @model_validator(mode="after")
    def _apply_backend_defaults(self) -> "LLMSettings":
        if self.backend == "lmstudio":
            if "host" not in self.model_fields_set:
                self.host = "http://localhost:1234"
            if "model" not in self.model_fields_set:
                self.model = ""
        return self


class WeatherSettings(_Section):
    default_location: str = ""          # e.g. "Mumbai". Empty = ask every time.
    timeout: float = Field(8.0, gt=0)


class SearchSettings(_Section):
    region: str = "us-en"               # "in-en" for India
    backend: str = "auto"               # "duckduckgo" = ask one engine only
    max_results: int = Field(5, ge=1, le=30)
    timeout: int = Field(8, ge=1)


class RemindersSettings(_Section):
    path: Path = Path.home() / ".assistant" / "reminders.json"


class CalendarSettings(_Section):
    path: Path = Path.home() / ".assistant" / "calendars"  # .ics file or directory of .ics files


class NotesSettings(_Section):
    path: Path = Path.home() / ".assistant" / "notes"  # directory of local Markdown notes


def _default_file_roots() -> list[Path]:
    home = Path.home()
    return [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Pictures",
        home / "Music",
        home / "Videos",
    ]


class FilesSettings(_Section):
    roots: list[Path] = Field(default_factory=_default_file_roots)
    max_depth: int = Field(4, ge=1, le=8)
    max_results: int = Field(10, ge=1, le=30)

    @field_validator("roots", mode="before")
    @classmethod
    def _coerce_roots(cls, value: Any) -> Any:
        if value is None:
            return _default_file_roots()
        if isinstance(value, str):
            parts = [p.strip() for p in value.replace("\n", ",").split(",") if p.strip()]
            return parts or _default_file_roots()
        if isinstance(value, list):
            cleaned = [p for p in value if str(p).strip()]
            return cleaned or _default_file_roots()
        return value


class PowerSettings(_Section):
    enabled: bool = True
    dry_run: bool = False # speak the whole conversation, but never touch the computer


class ToolsSettings(_Section):
    online: bool = True                 # weather and web search contact third-party servers
    weather: WeatherSettings = Field(default_factory=WeatherSettings)
    search: SearchSettings = Field(default_factory=SearchSettings)
    reminders: RemindersSettings = Field(default_factory=RemindersSettings)
    calendar: CalendarSettings = Field(default_factory=CalendarSettings)
    notes: NotesSettings = Field(default_factory=NotesSettings)
    files: FilesSettings = Field(default_factory=FilesSettings)
    power: PowerSettings = Field(default_factory=PowerSettings)


class NotificationsSettings(_Section):
    enabled: bool = True                # native OS desktop notifications for timers/alarms/reminders


class ShortcutsSettings(_Section):
    toggle_window: str = "Control+Shift+Space"  # unified desktop toggle hotkey (blank = disabled)


def default_models_dir() -> Path:
    return Path.home() / ".assistant" / "models"


def resolve_model_asset(raw: str | Path, models_dir: Path | None = None) -> Path:
    """Resolve a model file or cache directory relative to models_dir (~/.assistant/models).

    - Absolute paths and ~-prefixed paths are preserved as-is.
    - Relative paths starting with 'models/' strip the leading 'models' prefix and
      anchor inside models_dir (e.g. 'models/vad/silero_vad.onnx' -> '<models_dir>/vad/silero_vad.onnx').
    - Other relative paths anchor directly inside models_dir.
    """
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path
    base = (models_dir if models_dir is not None else default_models_dir()).expanduser()
    parts = path.parts
    if parts and parts[0] == "models":
        rel = Path(*parts[1:]) if len(parts) > 1 else Path()
        return base / rel
    return base / path


class Settings(_Section):
    onboarding_completed: bool = False
    models_dir: Path = Field(default_factory=default_models_dir)
    audio: AudioSettings = Field(default_factory=AudioSettings)
    vad: VADSettings = Field(default_factory=VADSettings)
    wake: WakeSettings = Field(default_factory=WakeSettings)
    stt: STTSettings = Field(default_factory=STTSettings)
    tts: TTSSettings = Field(default_factory=TTSSettings)
    intent_cnn: IntentCNNSettings = Field(default_factory=IntentCNNSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    tools: ToolsSettings = Field(default_factory=ToolsSettings)
    notifications: NotificationsSettings = Field(default_factory=NotificationsSettings)
    shortcuts: ShortcutsSettings = Field(default_factory=ShortcutsSettings)

    @field_validator("models_dir", mode="before")
    @classmethod
    def _default_blank_models_dir(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return default_models_dir()
        return value

    def resolve_model_path(self, raw: str | Path) -> Path:
        return resolve_model_asset(raw, self.models_dir)

    def with_resolved_model_paths(self) -> "Settings":
        """Return a copy of Settings with all relative model paths anchored under models_dir."""
        base = self.models_dir.expanduser()
        phonon_model = self.tts.phonon.model.strip()
        if phonon_model and not phonon_model.startswith("hf://"):
            resolved_phonon_model = str(resolve_model_asset(phonon_model, base))
        else:
            resolved_phonon_model = self.tts.phonon.model

        return self.model_copy(
            update={
                "models_dir": base,
                "vad": self.vad.model_copy(
                    update={"path": resolve_model_asset(self.vad.path, base)}
                ),
                "stt": self.stt.model_copy(
                    update={
                        "download_root": resolve_model_asset(self.stt.download_root, base),
                        "moonshine": self.stt.moonshine.model_copy(
                            update={
                                "download_root": resolve_model_asset(
                                    self.stt.moonshine.download_root, base
                                )
                            }
                        ),
                    }
                ),
                "tts": self.tts.model_copy(
                    update={
                        "path": resolve_model_asset(self.tts.path, base),
                        "phonon": self.tts.phonon.model_copy(
                            update={"model": resolved_phonon_model}
                        ),
                        "supertonic": self.tts.supertonic.model_copy(
                            update={
                                "model_dir": str(
                                    resolve_model_asset(self.tts.supertonic.model_dir, base)
                                )
                            }
                        ),
                        "kokoro": self.tts.kokoro.model_copy(
                            update={
                                "model": resolve_model_asset(self.tts.kokoro.model, base),
                                "voices": resolve_model_asset(self.tts.kokoro.voices, base),
                            }
                        ),
                    }
                ),
            }
        )


def default_config_path() -> Path:
    return Path.home() / ".assistant" / "config.yaml"


def load_settings(path: str | Path | None = None) -> Settings:
    """Defaults, overridden by a YAML file. With no path, uses ~/.assistant/config.yaml if it exists."""
    if path is None:
        path = default_config_path()
        if not path.exists():
            return Settings()
    file = Path(path)
    if not file.exists():
        raise ConfigError(f"settings file not found: {file}")
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        return Settings.model_validate(data)
    except (yaml.YAMLError, ValidationError) as e:
        raise ConfigError(f"{file}: {e}") from e


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def merge_settings(current: Settings, patch: dict[str, Any]) -> Settings:
    """Apply a partial nested dict patch to current settings and validate."""
    if not isinstance(patch, dict):
        raise ConfigError("settings patch must be a mapping")
    merged = _deep_merge(current.model_dump(mode="json"), patch)
    llm_patch = patch.get("llm")
    if isinstance(llm_patch, dict) and "backend" in llm_patch and llm_patch["backend"] != current.llm.backend:
        if "host" not in llm_patch:
            merged["llm"].pop("host", None)
        if "model" not in llm_patch:
            merged["llm"].pop("model", None)
    try:
        return Settings.model_validate(merged)
    except ValidationError as e:
        raise ConfigError(str(e)) from e


def save_settings(cfg: Settings, path: str | Path | None = None) -> Path:
    """Atomically write settings to YAML. Defaults to ~/.assistant/config.yaml."""
    target = Path(path).expanduser() if path is not None else default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    text = yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    return target
