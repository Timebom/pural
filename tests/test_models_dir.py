from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np

from assistant.config import (
    KokoroSettings,
    PhononSettings,
    RemindersSettings,
    Settings,
    STTSettings,
    SupertonicSettings,
    ToolsSettings,
    TTSSettings,
    VADSettings,
    default_models_dir,
    merge_settings,
    resolve_model_asset,
)
from assistant.controller import AssistantController
from assistant.diagnostics import Probes, run_diagnostics
from assistant.downloader import file_assets_for, target_status
from assistant.server import create_app
from assistant.speaker import Speaker


def test_default_models_dir_and_asset_resolution(tmp_path):
    assert default_models_dir() == Path.home() / ".assistant" / "models"
    cfg = Settings()
    assert cfg.models_dir == default_models_dir()

    custom = tmp_path / "my-models"
    # Relative 'models/...' strips the leading 'models' segment and anchors under models_dir
    assert resolve_model_asset("models/vad/silero_vad.onnx", custom) == custom / "vad" / "silero_vad.onnx"
    assert resolve_model_asset("models/whisper", custom) == custom / "whisper"
    # Bare relative path anchors directly under models_dir
    assert resolve_model_asset("tts/custom.onnx", custom) == custom / "tts" / "custom.onnx"
    # Absolute path is preserved untouched
    abs_file = tmp_path / "elsewhere" / "voice.onnx"
    assert resolve_model_asset(abs_file, custom) == abs_file

    # Blank models_dir patch resets to default ~/.assistant/models
    reset = merge_settings(Settings(models_dir=custom), {"models_dir": "   "})
    assert reset.models_dir == default_models_dir()


def test_with_resolved_model_paths_anchors_all_engines_and_preserves_hf_uri(tmp_path):
    base = tmp_path / "pural-models"
    cfg = Settings(
        models_dir=base,
        vad=VADSettings(path=Path("models/vad/silero_vad.onnx")),
        stt=STTSettings(download_root=Path("models/whisper")),
        tts=TTSSettings(
            path=Path("models/tts/en_GB-alba-medium.onnx"),
            phonon=PhononSettings(model="hf://someone/phonon"),
            supertonic=SupertonicSettings(model_dir="models/tts/supertonic"),
            kokoro=KokoroSettings(
                model=Path("models/tts/kokoro/kokoro-v1.0.onnx"),
                voices=Path("models/tts/kokoro/voices-v1.0.bin"),
            ),
        ),
    )
    resolved = cfg.with_resolved_model_paths()
    assert resolved.vad.path == base / "vad" / "silero_vad.onnx"
    assert resolved.stt.download_root == base / "whisper"
    assert resolved.stt.moonshine.download_root == base / "moonshine"
    assert resolved.tts.path == base / "tts" / "en_GB-alba-medium.onnx"
    assert resolved.tts.phonon.model == "hf://someone/phonon"
    assert resolved.tts.supertonic.model_dir == str(base / "tts" / "supertonic")
    assert resolved.tts.kokoro.model == base / "tts" / "kokoro" / "kokoro-v1.0.onnx"
    assert resolved.tts.kokoro.voices == base / "tts" / "kokoro" / "voices-v1.0.bin"


def test_downloader_and_diagnostics_use_models_dir(tmp_path):
    models_root = tmp_path / "custom-models"
    (models_root / "vad").mkdir(parents=True)
    (models_root / "tts").mkdir(parents=True)
    (models_root / "vad" / "silero_vad.onnx").write_bytes(b"vad")
    (models_root / "tts" / "en_GB-alba-medium.onnx").write_bytes(b"onnx")
    (models_root / "tts" / "en_GB-alba-medium.onnx.json").write_text("{}", encoding="utf-8")

    cfg = Settings(
        models_dir=models_root,
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "rem.json")),
    )
    assets = file_assets_for(cfg)
    assert assets["vad"][0].dest == models_root / "vad" / "silero_vad.onnx"
    assert assets["piper"][0].dest == models_root / "tts" / "en_GB-alba-medium.onnx"

    status_map = {name: present for name, present, _ in target_status(cfg)}
    assert status_map["vad"] is True
    assert status_map["piper"] is True

    probes = Probes(
        audio_devices=lambda: [{"index": 0, "name": "Mic", "inputs": 1, "outputs": 1,
                                "default_rate": 16000, "is_default_input": True, "is_default_output": True}],
        has_module=lambda _m: True,
        battery_present=lambda: False,
    )
    results = {r.name: r for r in run_diagnostics(cfg, probes=probes)}
    assert results["Models Dir"].status == "ok"
    assert str(models_root) in results["Models Dir"].detail
    assert results["Silero VAD"].status == "ok"
    assert results["Piper TTS"].status == "ok"


def test_server_unmutes_when_tts_recovers_after_setting_models_dir(tmp_path):
    empty_dir = tmp_path / "empty-models"
    empty_dir.mkdir()
    good_dir = tmp_path / "good-models"
    (good_dir / "tts").mkdir(parents=True)
    (good_dir / "tts" / "en_GB-alba-medium.onnx").write_bytes(b"voice")

    class DummyTTS:
        def synthesize(self, text: str):
            return np.zeros(8, dtype=np.float32), 22050

    def factory(cfg: Settings) -> AssistantController:
        resolved = cfg.with_resolved_model_paths()
        if resolved.tts.path.is_file():
            return AssistantController(cfg, speaker=Speaker(DummyTTS()), tts_problem=None)
        return AssistantController(cfg, speaker=None, tts_problem=f"Piper voice not found: {resolved.tts.path}")

    cfg = Settings(
        models_dir=empty_dir,
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=factory,
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        # Initially missing models -> speaker is None, muted=True, tts_problem populated
        health = client.get("/api/health").json()
        assert health["muted"] is True
        assert health["has_speaker"] is False
        assert "Piper voice not found" in (health["tts_problem"] or "")

        # Attempting to unmute without TTS explains why instead of pretending
        unmute = client.post("/api/mute", json={"muted": False}).json()
        assert unmute["muted"] is True
        assert unmute["has_speaker"] is False

        # Previewing good_dir via /api/models/status before saving
        preview = client.get("/api/models/status", params={"models_dir": str(good_dir)}).json()
        assert preview["models_dir"] == str(good_dir)
        assert preview["exists"] is True

        # Pointing models_dir to good_dir via PATCH /api/config recovers TTS AND auto-unmutes!
        patched = client.patch("/api/config", json={"models_dir": str(good_dir)}).json()
        assert patched["has_speaker"] is True
        assert patched["tts_problem"] is None
        health_after = client.get("/api/health").json()
        assert health_after["has_speaker"] is True
        assert health_after["muted"] is False


def test_server_models_download_and_pick_directory(tmp_path, monkeypatch):
    target_dir = tmp_path / "dl-models"
    downloaded: list[tuple[str, Path]] = []

    def fake_download_target(name, cfg, *, force=False, client=None, log_fn=print):
        resolved = cfg.with_resolved_model_paths()
        downloaded.append((name, resolved.models_dir))
        (resolved.models_dir / "tts").mkdir(parents=True, exist_ok=True)
        (resolved.models_dir / "tts" / "en_GB-alba-medium.onnx").write_bytes(b"voice")
        return [f"[DOWNLOADED] {name}"]

    monkeypatch.setattr("assistant.downloader.download_target", fake_download_target)
    monkeypatch.setattr(
        "assistant.server._pick_directory_native",
        lambda initial=None: {"path": str(target_dir), "cancelled": False, "supported": True, "error": None},
    )

    class DummyTTS:
        def synthesize(self, text: str):
            return np.zeros(8, dtype=np.float32), 22050

    def factory(cfg: Settings) -> AssistantController:
        resolved = cfg.with_resolved_model_paths()
        if resolved.tts.path.is_file():
            return AssistantController(cfg, speaker=Speaker(DummyTTS()))
        return AssistantController(cfg, speaker=None, tts_problem="missing")

    cfg = Settings(
        models_dir=tmp_path / "initial-empty",
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=factory,
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        picked = client.post("/api/system/pick-directory", json={"initial_dir": str(tmp_path)}).json()
        assert picked["path"] == str(target_dir)
        assert picked["supported"] is True

        res = client.post(
            "/api/models/download",
            json={"targets": ["vad", "piper"], "models_dir": str(target_dir)},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["has_speaker"] is True
        assert body["muted"] is False
        assert downloaded == [("vad", target_dir), ("piper", target_dir)]

        # Reject unknown target cleanly
        bad = client.post("/api/models/download", json={"targets": ["nonexistent"]})
        assert bad.status_code == 422

        # Status includes approximate size_mb and download/status reports idle after completion
        status = client.get("/api/models/status").json()
        assert all("size_mb" in t and t["size_mb"] > 0 for t in status["targets"])
        dl_status = client.get("/api/models/download/status").json()
        assert dl_status["active"] is False
        assert dl_status["progress"] is None


def test_server_models_download_streams_progress_over_websocket(tmp_path, monkeypatch):
    from assistant.downloader import DownloadProgress

    def fake_download_with_progress(name, cfg, *, force=False, client=None, log_fn=print, progress_cb=None):
        if progress_cb is not None:
            progress_cb(
                DownloadProgress(
                    target=name,
                    phase="downloading",
                    asset="Kokoro 82M ONNX",
                    downloaded_bytes=169_000_000,
                    total_bytes=338_000_000,
                    percent=50.0,
                    detail="169.0 MB / 338.0 MB",
                )
            )
            progress_cb(
                DownloadProgress(
                    target=name,
                    phase="done",
                    asset="Kokoro 82M ONNX",
                    downloaded_bytes=338_000_000,
                    total_bytes=338_000_000,
                    percent=100.0,
                    detail="Downloaded 338.0 MB",
                )
            )
        return [f"[DOWNLOADED] {name}"]

    monkeypatch.setattr("assistant.downloader.download_target", fake_download_with_progress)

    cfg = Settings(
        models_dir=tmp_path / "models",
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=lambda s: AssistantController(s, speaker=None),
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["download_progress"] is None

            res = client.post("/api/models/download", json={"targets": ["kokoro"]})
            assert res.status_code == 200

            frames = []
            for _ in range(10):
                frame = ws.receive_json()
                frames.append(frame)
                if frame.get("type") == "config_updated":
                    break

            prog_frames = [f for f in frames if f.get("type") == "download_progress"]
            assert any(f.get("percent") == 50.0 and f.get("active") is True for f in prog_frames)
            assert any(f.get("phase") == "done" and f.get("active") is False for f in prog_frames)
