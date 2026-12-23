from collections.abc import Callable
from pathlib import Path

import numpy as np

from assistant.config import STTSettings
from assistant.interfaces import STT

DEFAULT_ENGINE = "whisper" # factory default


class FasterWhisperSTT:
    """Satisfies the STT protocol: transcribe(audio) -> str."""

    def __init__(
        self,
        model: str = "base.en",
        download_root: str | Path = "../models/whisper",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            model,
            device=device,
            compute_type=compute_type,
            download_root=str(Path(download_root).expanduser()),
        )

    def transcribe(self, audio: np.ndarray) -> str:
        """audio: float32 mono 16kHz in [-1, 1]. Returns plain text ("" if nothing heard)."""
        if audio.size < 1600: # under 0.1 seconds: nothing to transcribe
            return ""
        segments, _info = self._model.transcribe(
            audio, language="en", beam_size=1
        )
        # `segments` is a lazy generator: the real work happens as we iterate.
        return " ".join(t for seg in segments if (t := seg.text.strip()))


class MoonshineSTT:
    """Moonshine through the moonshine-voice package. Download the model on first use
    or local model directory."""

    def __init__(self, model: str = "base", download_root: str | Path = "models/moonshine") -> None:
        from moonshine_voice import ModelArch, Transcriber, get_model_for_language

        path, arch = get_model_for_language(
            "en",
            ModelArch[model.upper()],
            cache_root=Path(download_root).expanduser()
        )
        self._transcriber = Transcriber(model_path=path, model_arch=arch)

    def transcribe(self, audio: np.ndarray) -> str:
        """audio: float32 mono 16kHz in [-1, 1]. Returns plain text ("" if nothing heard)."""
        if audio.size < 1600:
            return ""
        # The whole clip at once: our VAD has already found where it ends.
        transcript = self._transcriber.transcribe_without_streaming(audio.tolist(), 16_000)
        return " ".join(t for line in transcript.lines if (t := line.text.strip()))

    def close(self) -> None:
        transcriber = getattr(self, "_transcriber", None)
        if transcriber is not None:
            self._transcriber = None
            close_fn = getattr(transcriber, "close", None)
            if callable(close_fn):
                close_fn()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def _whisper(cfg: STTSettings) -> STT:
    return FasterWhisperSTT(cfg.model, cfg.download_root, cfg.device, cfg.compute_type)


def _moonshine(cfg: STTSettings) -> STT:
    return MoonshineSTT(cfg.moonshine.model, cfg.moonshine.download_root)

ENGINES: dict[str, tuple[str, Callable[[STTSettings], STT]]] = {
    "whisper": ("Whisper (faster-whisper)", _whisper),
    "moonshine": ("Moonshine, English (moonshine-voice)", _moonshine),
}


def create_stt(cfg: STTSettings, engine: str | None = None) -> STT:
    """Build the chosen engine. `engine` (from the command line) beats the config file."""
    name = engine or cfg.engine
    if name not in ENGINES:
        raise ValueError(f"unknown STT engine {name!r}; choose from {', '.join(ENGINES)}")
    return ENGINES[name][1](cfg)


def describe_engines(current: str) -> str:
    lines = []
    for name, (about, _) in ENGINES.items():
        tags = [t for t, on in (("factory default", name == DEFAULT_ENGINE),
                                ("selected", name == current)) if on]
        note = f"  [{', '.join(tags)}]" if tags else ""
        lines.append(f"  {name:<11} {about}{note}")
    return "STT engines:\n" + "\n".join(lines)
