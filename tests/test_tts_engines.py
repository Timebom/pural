import sys
from types import SimpleNamespace

import numpy as np
import pytest

from assistant import tts
from assistant.config import ConfigError, TTSSettings, load_settings
from assistant.tts import create_tts, describe_engines


def test_factory_default_is_piper():
    assert TTSSettings().engine == "piper"


def test_an_old_config_with_only_a_path_still_loads(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("tts:\n  path: voice.onnx\n", encoding="utf-8")
    cfg = load_settings(file)
    assert cfg.tts.engine == "piper"
    assert str(cfg.tts.path) == "voice.onnx"


def test_unknown_engine_in_config_is_a_readable_error(tmp_path):
    file = tmp_path / "config.yaml"
    file.write_text("tts:\n  engine: espeak\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="engine"):
        load_settings(file)


def test_unknown_engine_name_lists_the_choices():
    with pytest.raises(ValueError, match="piper, phonon, supertonic, kokoro"):
        create_tts(TTSSettings(), "espeak")


def test_phonon_gets_the_config_and_returns_float32(monkeypatch):
    seen = {}

    class FakeTTS:
        sample_rate = 24000

        def __init__(self, *args, **kwargs):
            seen.clear()
            seen.update(kwargs)
            if args:
                seen["model"] = args[0]

        def synth(self, text, voice=None):
            seen.update(text=text, used_voice=voice)
            return np.zeros((1, 3), dtype=np.float64)

    monkeypatch.setitem(sys.modules, "ptts", SimpleNamespace(TTS=FakeTTS))
    # Default model is empty -> omits model arg so ptts downloads DEFAULT_MODEL from HF Hub
    samples, rate = create_tts(TTSSettings(engine="phonon")).synthesize("hi")
    assert (samples.shape, samples.dtype, rate) == ((3,), np.float32, 24000)
    assert seen == {"lang": "en", "quant": "q8", "text": "hi", "used_voice": "Zoey"}

    # Explicit HF repo or local path is forwarded
    create_tts(TTSSettings(engine="phonon", phonon={"model": "hf://gradium/phonon-31m-en"})).synthesize("ok")
    assert seen["model"] == "hf://gradium/phonon-31m-en"


def test_the_command_line_name_beats_the_config(monkeypatch):
    monkeypatch.setitem(tts.ENGINES, "piper", ("x", lambda cfg: "piper built"))
    assert create_tts(TTSSettings(engine="phonon"), "piper") == "piper built"


def test_supertonic_passes_settings_and_flattens_the_audio(monkeypatch):
    seen = {}

    class FakeTTS:
        sample_rate = 44100

        def __init__(self, model, **kwargs):
            seen.update(**kwargs, model=model)

        def get_voice_style(self, name):
            return f"style-{name}"

        def synthesize(self, text, **kwargs):
            seen.update(kwargs, text=text)
            return np.zeros((1, 4), dtype=np.float32), np.array([0.1])

    monkeypatch.setitem(sys.modules, "supertonic", SimpleNamespace(TTS=FakeTTS))
    samples, rate = create_tts(TTSSettings(engine="supertonic")).synthesize("hi")
    assert (samples.shape, rate) == ((4,), 44100)
    assert seen == {"model": "supertonic-3", "model_dir": "models/tts/supertonic", "text": "hi", "voice_style": "style-F1",
                    "total_steps": 8, "speed": 1.05, "lang": "en"}


def test_kokoro_names_the_missing_files(tmp_path):
    cfg = TTSSettings(engine="kokoro", kokoro={"model": tmp_path / "m.onnx",
                                               "voices": tmp_path / "v.bin"})
    with pytest.raises(FileNotFoundError, match="v.bin"):
        create_tts(cfg)


def test_kokoro_rejects_an_unknown_voice(monkeypatch, tmp_path):
    class FakeKokoro:
        def __init__(self, model, voices):
            pass

        def get_voices(self):
            return ["af_heart"]

    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=FakeKokoro))
    (tmp_path / "m").touch()
    (tmp_path / "v").touch()
    cfg = TTSSettings(engine="kokoro", kokoro={"model": tmp_path / "m",
                                               "voices": tmp_path / "v", "voice": "nobody"})
    with pytest.raises(ValueError, match="nobody"):
        create_tts(cfg)


def test_listing_marks_default_and_selection():
    lines = describe_engines("phonon").splitlines()
    assert "[factory default]" in lines[1]
    assert "[selected]" in lines[2]


def test_kokoro_flattens_audio_and_supertonic_expands_tilde(monkeypatch, tmp_path):
    class FakeKokoro:
        def __init__(self, model, voices):
            pass

        def get_voices(self):
            return ["af_heart"]

        def create(self, text, **kwargs):
            return np.zeros((1, 5), dtype=np.float64), 24000

    monkeypatch.setitem(sys.modules, "kokoro_onnx", SimpleNamespace(Kokoro=FakeKokoro))
    (tmp_path / "m").touch()
    (tmp_path / "v").touch()
    cfg = TTSSettings(engine="kokoro", kokoro={"model": tmp_path / "m", "voices": tmp_path / "v"})
    samples, rate = create_tts(cfg).synthesize("hello")
    assert (samples.shape, samples.dtype, rate) == ((5,), np.float32, 24000)

    seen_dir = {}

    class FakeST:
        sample_rate = 44100

        def __init__(self, model, model_dir):
            seen_dir["dir"] = model_dir

        def get_voice_style(self, voice):
            return voice

    monkeypatch.setitem(sys.modules, "supertonic", SimpleNamespace(TTS=FakeST))
    create_tts(TTSSettings(engine="supertonic", supertonic={"model_dir": "~/my-supertonic"}))
    assert not seen_dir["dir"].startswith("~") and seen_dir["dir"].endswith("my-supertonic")


def test_resolve_piper_espeak_dir_handles_pyinstaller_meipass(monkeypatch, tmp_path):
    missing = tmp_path / "nope"
    meipass = tmp_path / "bundle"
    loader_data = meipass / "espeakng_loader" / "espeak-ng-data"
    loader_data.mkdir(parents=True)
    (loader_data / "phontab").write_bytes(b"p")

    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    assert tts._resolve_piper_espeak_dir(missing) == loader_data

    piper_data = meipass / "piper" / "espeak-ng-data"
    piper_data.mkdir(parents=True)
    (piper_data / "phontab").write_bytes(b"p")
    assert tts._resolve_piper_espeak_dir(missing) == piper_data
