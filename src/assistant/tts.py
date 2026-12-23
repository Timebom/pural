import io
import sys
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from assistant.config import TTSSettings
from assistant.interfaces import TTS

DEFAULT_ENGINE = "piper" # factory default


def _resolve_piper_espeak_dir(default_dir: Path | None = None) -> Path | None:
    """Locate a valid espeak-ng-data directory containing phontab (works in PyInstaller bundles)."""
    candidates: list[Path] = []
    if default_dir is not None:
        candidates.append(Path(default_dir))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        candidates.append(base / "piper" / "espeak-ng-data")
        candidates.append(base / "espeakng_loader" / "espeak-ng-data")
    for candidate in candidates:
        if (candidate / "phontab").is_file():
            return candidate
    return None


class PiperTTS:
    """Satisfies the TTS protocol: synthesize(text) -> (float32 samples, rate)."""

    def __init__(self, model_path: str | Path) -> None:
        path = Path(model_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"Piper voice not found: {path}")
        from piper import PiperVoice
        from piper.phonemize_espeak import ESPEAK_DATA_DIR

        espeak_dir = _resolve_piper_espeak_dir(Path(ESPEAK_DATA_DIR))
        if espeak_dir is not None:
            self._voice = PiperVoice.load(str(path), espeak_data_dir=espeak_dir)
        else:
            self._voice = PiperVoice.load(str(path))  # slow: load once, reuse

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav_file:
            self._voice.synthesize_wav(text, wav_file)
        buffer.seek(0)
        with wave.open(buffer, "rb") as wav_file:
            rate = wav_file.getframerate()
            pcm = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype=np.int16)
        return pcm.astype(np.float32) / 32768.0, rate


class PhononTTS:
    """Phonon through the ptts package.

    Empty model (default) or an 'hf://owner/name' URI downloads automatically from
    Hugging Face Hub on first use; a local directory path loads offline."""

    def __init__(self, model: str = "", voice: str = "Zoey", quant: str = "q8") -> None:
        import ptts

        self._voice = voice or None  # None = the model's built-in voice 'default'
        model = model.strip()
        if not model:
            self._tts = ptts.TTS(lang="en", quant=quant)
        else:
            resolved = str(Path(model).expanduser()) if model.startswith("~") else model
            self._tts = ptts.TTS(resolved, lang="en", quant=quant)

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        samples = self._tts.synth(text, voice=self._voice)
        return np.asarray(samples, dtype=np.float32).reshape(-1), self._tts.sample_rate


class SupertonicTTS:
    """Supertonic 3 through the supertonic package. Downloads the models on first use."""

    def __init__(
        self,
        model_dir: str = "models/tts/supertonic",
        voice: str = "F1",
        speed: float = 1.05,
        steps: int = 8,
        lang: str = "en"
    ) -> None:
        import supertonic

        resolved_dir = str(Path(model_dir).expanduser()) if str(model_dir).startswith("~") else str(model_dir)
        self._tts = supertonic.TTS(model="supertonic-3", model_dir=resolved_dir)
        self._style = self._tts.get_voice_style(voice)
        self._speed = speed
        self._steps = steps
        self._lang = lang

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        wav, _duration = self._tts.synthesize(
            text,
            voice_style=self._style,
            total_steps=self._steps,
            speed=self._speed,
            lang=self._lang
        )
        # This library return shape (1, samples); we want a flat mono array.
        return np.asarray(wav, dtype=np.float32).reshape(-1), self._tts.sample_rate


class KokoroTTS:
    """Kokoro 82M through the kokoro-onnx package. Needs two files downloaded by user."""

    def __init__(
        self,
        model_path: str | Path,
        voices_path: str | Path,
        voice: str = "af_heart",
        speed: float = 1.0,
        lang: str = "en-us",
    ) -> None:
        model, voices = Path(model_path).expanduser(), Path(voices_path).expanduser()
        missing = [str(p) for p in (model, voices) if not p.exists()]
        if missing:
            raise FileNotFoundError(f"Kokoro files not found: {', '.join(missing)}")

        from kokoro_onnx import Kokoro

        self._kokoro = Kokoro(str(model), str(voices))
        if voice not in self._kokoro.get_voices():
            raise ValueError(f"Kokoro has no voice {voice!r}")
        self._voice = voice
        self._speed = speed
        self._lang = lang

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        samples, rate = self._kokoro.create(
            text,
            voice=self._voice,
            speed=self._speed,
            lang=self._lang
        )
        return np.asarray(samples, dtype=np.float32).reshape(-1), rate


def _piper(cfg: TTSSettings) -> TTS:
    return PiperTTS(cfg.path)


def _phonon(cfg: TTSSettings) -> TTS:
    return PhononTTS(cfg.phonon.model, cfg.phonon.voice, cfg.phonon.quant)


def _supertonic(cfg: TTSSettings) -> TTS:
    s = cfg.supertonic
    return SupertonicTTS(s.model_dir, s.voice, s.speed, s.steps, s.lang)


def _kokoro(cfg: TTSSettings) -> TTS:
    k = cfg.kokoro
    return KokoroTTS(k.model, k.voices, k.voice, k.speed, k.lang)

ENGINES: dict[str, tuple[str, Callable[[TTSSettings], TTS]]] = {
    "piper": ("Piper voice file", _piper),
    "phonon": ("Phonon 31m, English (ptts)", _phonon),
    "supertonic": ("Supertonic 3 (supertonic)", _supertonic),
    "kokoro": ("Kokoro 82M (kokoro-onnx)", _kokoro),
}

def create_tts(cfg: TTSSettings, engine: str | None = None) -> TTS:
    """Build the chosen engine. `engine` (from the command line) beats the config file."""
    name = engine or cfg.engine
    if name not in ENGINES:
        raise ValueError(f"unknown TTS engine {name!r}; choose from {', '.join(ENGINES)}")
    return ENGINES[name][1](cfg)

def describe_engines(current: str) -> str:
    lines = []
    for name, (about, _) in ENGINES.items():
        tags = [t for t, on in (("factory default", name == DEFAULT_ENGINE),
                                ("selected", name == current)) if on]
        note = f"  [{', '.join(tags)}]" if tags else ""
        lines.append(f"  {name:<11} {about}{note}")
    return "TTS engines:\n" + "\n".join(lines)
