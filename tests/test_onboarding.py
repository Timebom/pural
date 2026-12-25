from fastapi.testclient import TestClient

from assistant.config import RemindersSettings, Settings, ToolsSettings
from assistant.controller import AssistantController
from assistant.server import _TTS_PREVIEW_ENGINES, create_app, resolve_tts_sample_path


def test_bundled_tts_preview_samples_exist_and_are_valid_wav():
    import wave

    for engine in _TTS_PREVIEW_ENGINES:
        path = resolve_tts_sample_path(engine)
        assert path is not None and path.is_file(), f"missing preview sample for {engine}"
        with wave.open(str(path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getframerate() >= 22050
            assert wf.getnframes() > int(wf.getframerate() * 0.5)  # at least 0.5s of audio

    assert resolve_tts_sample_path("bogus") is None


def test_onboarding_flag_and_tts_preview_endpoint(tmp_path):
    played: list[tuple[int, int]] = []

    class FakeController(AssistantController):
        def play_audio_clip(self, samples, rate: int) -> bool:
            played.append((len(samples), rate))
            return True

    cfg = Settings(
        onboarding_completed=False,
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=lambda c: FakeController(c, speaker=None),
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        # First-run health & WS snapshot both advertise onboarding_completed=False
        assert client.get("/api/health").json()["onboarding_completed"] is False
        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["onboarding_completed"] is False

        # Voice preview plays bundled WAV even when speaker is None (muted / before model download)
        for engine in _TTS_PREVIEW_ENGINES:
            res = client.post(f"/api/tts/preview/{engine}")
            assert res.status_code == 200
            body = res.json()
            assert body["played"] is True
            assert body["engine"] == engine
            assert body["duration"] > 0.5

        assert len(played) == len(_TTS_PREVIEW_ENGINES)
        assert all(rate >= 22050 for _, rate in played)

        # Invalid engine returns 422
        assert client.post("/api/tts/preview/not-an-engine").status_code == 422

        # Completing onboarding persists onboarding_completed=True
        patched = client.patch("/api/config", json={"onboarding_completed": True})
        assert patched.status_code == 200
        assert patched.json()["config"]["onboarding_completed"] is True
        assert client.get("/api/health").json()["onboarding_completed"] is True
