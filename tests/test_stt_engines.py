import sys
from types import SimpleNamespace

import numpy as np
import pytest

from assistant import stt
from assistant.config import ConfigError, STTSettings, load_settings


def test_factory_default_is_whisper():
    assert STTSettings().engine == "whisper"


def test_an_old_config_still_loads(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("stt:\n  model: base.en\n  download_root: models/whisper\n", encoding="utf-8")
    assert load_settings(file).stt.engine == "whisper"


def test_a_bad_moonshine_model_is_a_readable_error(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("stt:\n  moonshine:\n    model: huge\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="model"):
        load_settings(file)


def test_unknown_engine_lists_the_choices():
    with pytest.raises(ValueError, match="whisper, moonshine"):
        stt.create_stt(STTSettings(), "vosk")


@pytest.fixture
def fake_moonshine(monkeypatch):
    seen = {}

    class FakeTranscriber:
        def __init__(self, model_path, model_arch):
            seen.update(path=model_path, arch=model_arch)

        def transcribe_without_streaming(self, audio, sample_rate):
            seen.update(samples=len(audio), rate=sample_rate)
            lines = [SimpleNamespace(text=" set a timer "), SimpleNamespace(text=""),
                     SimpleNamespace(text="for five minutes.")]
            return SimpleNamespace(lines=lines[:1] + lines[2:])

    def get_model(language, arch, cache_root):
        seen.update(language=language, root=str(cache_root))
        return "/models/x", arch

    monkeypatch.setitem(sys.modules, "moonshine_voice", SimpleNamespace(
        ModelArch={"BASE": "base-arch", "TINY": "tiny-arch"},
        Transcriber=FakeTranscriber, get_model_for_language=get_model))
    return seen


def test_moonshine_joins_lines(fake_moonshine):
    engine = stt.create_stt(STTSettings(engine="moonshine"))
    assert engine.transcribe(np.zeros(16_000, np.float32)) == "set a timer for five minutes."
    assert fake_moonshine == {"language": "en", "root": "models/moonshine", "path": "/models/x",
                              "arch": "base-arch", "samples": 16_000, "rate": 16_000}


def test_moonshine_skips_tiny_clips(fake_moonshine):
    engine = stt.create_stt(STTSettings(engine="moonshine"))
    assert engine.transcribe(np.zeros(100, np.float32)) == ""
    assert "samples" not in fake_moonshine
