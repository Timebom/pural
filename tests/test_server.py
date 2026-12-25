import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from assistant.config import (
    ConfigError,
    LLMSettings,
    RemindersSettings,
    Settings,
    ToolsSettings,
    load_settings,
    merge_settings,
    save_settings,
)
from assistant.controller import AssistantController
from assistant.core.dispatcher import Dispatcher
from assistant.diagnostics import Probes
from assistant.interfaces import FollowUp, ToolResult
from assistant.llm.base import LLMError
from assistant.runtime import ToolRuntime
from assistant.server import create_app
from assistant.speaker import Speaker
from assistant.tools.reminders import ReminderService
from assistant.tools.timer import TimerManager


class _FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        self.spoken.append(text)
        return np.ones(8, dtype=np.float32), 22050


class _StubBackend:
    pass


DEVICES = [
    {"index": 0, "name": "Test Mic", "inputs": 1, "outputs": 0,
     "is_default_input": True, "is_default_output": False},
    {"index": 1, "name": "Test Speakers", "inputs": 0, "outputs": 2,
     "is_default_input": False, "is_default_output": True},
]


def _make_app(
    tmp_path,
    *,
    voice_capture=None,
    wake_runner=None,
    enable_default_voice=False,
    list_models_fn=None,
    static_dir=None,
    player=None,
):
    cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "reminders.json")),
    )
    notify_holder: list = []
    created: list[AssistantController] = []

    def controller_factory(settings: Settings) -> AssistantController:
        tts = _FakeTTS()
        speaker = Speaker(tts, player=player or (lambda s, r: None))

        def runtime_factory(notify, s):
            notify_holder.append(notify)
            d = Dispatcher()
            timers = TimerManager(on_fire=notify)
            reminders = ReminderService(s.tools.reminders.path, on_fire=notify)
            d.register("get_time", lambda slots: ToolResult(True, "It's 6 PM."))
            d.register("set_timer", lambda slots: (
                ToolResult(False, "For how long?", follow_up=FollowUp("set_timer", "duration"))
                if "duration" not in slots
                else ToolResult(True, f"Timer set for {slots['duration']}.")
            ))
            return ToolRuntime(dispatcher=d, timers=timers, reminders=reminders)

        ctrl = AssistantController(settings, speaker=speaker, runtime_factory=runtime_factory)
        created.append(ctrl)
        return ctrl

    probes = Probes(
        volume_backend=_StubBackend,
        music_backend=_StubBackend,
        power_backend=_StubBackend,
        llm_check=lambda c: (None, c.model),
        audio_devices=lambda: DEVICES,
        has_module=lambda name: True,
        battery_present=lambda: True,
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=controller_factory,
        voice_capture=voice_capture,
        wake_runner=wake_runner,
        enable_default_voice=enable_default_voice,
        diagnostic_probes=probes,
        list_models_fn=list_models_fn or (lambda c: ["llama-3.2-3b-instruct", "phi-4-mini"]),
        list_devices_fn=lambda: DEVICES,
        static_dir=static_dir,
    )
    return app, notify_holder, created


# ---- Config merge & save ----------------------------------------------------

def test_merge_settings_resets_backend_defaults_on_switch_and_persists(tmp_path):
    base = Settings()
    switched = merge_settings(base, {"llm": {"enabled": True, "backend": "lmstudio"}})
    assert (switched.llm.backend, switched.llm.host, switched.llm.model) == (
        "lmstudio", "http://localhost:1234", ""
    )
    explicit = merge_settings(base, {"llm": {"backend": "lmstudio", "host": "http://127.0.0.1:9999", "model": "qwen"}})
    assert (explicit.llm.host, explicit.llm.model) == ("http://127.0.0.1:9999", "qwen")

    out_path = save_settings(switched, tmp_path / "config.yaml")
    reloaded = load_settings(out_path)
    assert reloaded.llm.backend == "lmstudio" and reloaded.llm.host == "http://localhost:1234"

    with pytest.raises(ConfigError):
        merge_settings(base, {"llm": {"unknown_key": 123}})


# ---- REST endpoints ---------------------------------------------------------

def test_health_status_audio_and_cors(tmp_path):
    app, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        h = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
        assert h.status_code == 200
        assert h.json()["ok"] is True and h.json()["state"] == "idle"
        assert h.headers.get("access-control-allow-origin") == "http://localhost:5173"

        evil = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
        assert "access-control-allow-origin" not in evil.headers

        st = client.get("/api/status").json()
        assert len(st["checks"]) >= 10
        assert sum(st["summary"].values()) == len(st["checks"])

        devs = client.get("/api/audio/devices").json()
        assert devs["error"] is None and len(devs["devices"]) == 2


def test_config_get_patch_reload_and_validation(tmp_path):
    app, _, created = _make_app(tmp_path)
    with TestClient(app) as client:
        client.post("/api/mute", json={"muted": True})
        res = client.patch("/api/config", json={"llm": {"enabled": True, "backend": "lmstudio"}})
        assert res.status_code == 200
        data = res.json()
        assert data["config"]["llm"]["backend"] == "lmstudio"
        assert data["config"]["llm"]["host"] == "http://localhost:1234"
        assert len(created) == 2
        assert created[0]._closed is True            # old controller shut down cleanly
        assert created[1].muted is True              # mute state preserved across reload
        assert (tmp_path / "config.yaml").exists()

        bad = client.patch("/api/config", json={"wake": {"treshold": 0.9}})
        assert bad.status_code == 422


def test_llm_models_endpoint_success_and_error(tmp_path):
    app, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        ok = client.get("/api/llm/models?backend=lmstudio")
        assert ok.status_code == 200
        assert ok.json()["backend"] == "lmstudio"
        assert ok.json()["host"] == "http://localhost:1234"
        assert ok.json()["models"] == ["llama-3.2-3b-instruct", "phi-4-mini"]
        assert ok.json()["error"] is None

        bad = client.get("/api/llm/models?backend=nope")
        assert bad.status_code == 422

    app_err, _, _ = _make_app(
        tmp_path,
        list_models_fn=lambda c: (_ for _ in ()).throw(LLMError("server offline")),
    )
    with TestClient(app_err) as client:
        err = client.get("/api/llm/models").json()
        assert err["models"] == [] and err["error"] == "server offline"


def test_chat_history_cancel_and_voice_endpoints(tmp_path):
    app, _, _ = _make_app(tmp_path, voice_capture=lambda ctrl, cfg: "what time is it")
    with TestClient(app) as client:
        ask = client.post("/api/chat", json={"text": "set a timer", "speak": False})
        assert ask.status_code == 200
        assert ask.json() == {"text": "For how long?", "awaiting_answer": True}

        assert client.post("/api/cancel").json()["ok"] is True

        voice = client.post("/api/voice/listen?speak=false")
        assert voice.status_code == 200
        assert voice.json() == {"transcript": "what time is it", "reply": "It's 6 PM.", "awaiting_answer": False}

        hist = client.get("/api/history").json()["history"]
        assert any(m["type"] == "assistant" and m["text"] == "It's 6 PM." for m in hist)

        assert client.post("/api/chat", json={"text": "   "}).status_code == 422

    app_no_voice, _, _ = _make_app(tmp_path, enable_default_voice=False)
    with TestClient(app_no_voice) as client:
        assert client.post("/api/voice/listen").status_code == 503


def test_static_dir_serves_ui_bundle(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<h1>Pural UI</h1>", encoding="utf-8")
    app, _, _ = _make_app(tmp_path, static_dir=dist)
    with TestClient(app) as client:
        res = client.get("/")
        assert res.status_code == 200 and "Pural UI" in res.text


# ---- WebSocket --------------------------------------------------------------

def test_websocket_snapshot_ping_chat_mute_and_background_announcement(tmp_path):
    app, notify_holder, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot" and snap["state"] == "idle"

            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

            ws.send_json({"type": "mute", "muted": True})
            assert ws.receive_json() == {"type": "mute", "muted": True}

            ws.send_json({"type": "chat", "text": "what time is it", "speak": False})
            seen = [ws.receive_json() for _ in range(4)]
            assert [m["type"] for m in seen] == ["user", "state", "assistant", "state"]
            assert seen[2]["text"] == "It's 6 PM."
            assert seen[3]["state"] == "idle"

            # Simulate a background timer thread firing while the UI is connected
            t = threading.Thread(target=notify_holder[0], args=("Your timer for 1 minute is done.",))
            t.start()
            t.join(timeout=2)
            ann = ws.receive_json()
            assert ann["type"] == "announcement"
            assert ann["text"] == "Your timer for 1 minute is done."

            ws.send_json({"type": "unknown_cmd"})
            err = ws.receive_json()
            assert err["type"] == "error"


def test_stop_endpoint_interrupts_active_speech(tmp_path):
    started = threading.Event()
    stopped = threading.Event()

    def slow_player(samples, rate, stop_event=None):
        started.set()
        if stop_event is not None and stop_event.wait(timeout=2.0):
            stopped.set()
            return False
        return True

    app, _, _ = _make_app(tmp_path, player=slow_player)
    with TestClient(app) as client:
        t = threading.Thread(
            target=lambda: client.post("/api/chat", json={"text": "what time is it", "speak": True})
        )
        t.start()
        assert started.wait(timeout=2.0)
        res = client.post("/api/stop")
        assert res.status_code == 200 and res.json()["stopped"] is True
        assert stopped.wait(timeout=2.0)
        t.join(timeout=2.0)


def test_wake_mode_lifecycle_ptt_cooperation_and_unavailable(tmp_path):
    fired = threading.Event()
    utterances = iter(["what time is it"])

    def fake_wake(ctrl, cfg, stop_event):
        try:
            text = next(utterances)
            fired.set()
            return text
        except StopIteration:
            stop_event.wait(timeout=2.0)
            return ""

    app, _, _ = _make_app(
        tmp_path,
        voice_capture=lambda ctrl, cfg: "what time is it",
        wake_runner=fake_wake,
    )
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["wake_available"] is True and snap["wake_enabled"] is False

            res = client.post("/api/wake", json={"enabled": True})
            assert res.status_code == 200 and res.json()["enabled"] is True
            assert fired.wait(timeout=2.0)

            # Drain WS frames until we see the wake-triggered assistant reply
            seen_types = []
            for _ in range(10):
                frame = ws.receive_json()
                seen_types.append(frame["type"])
                if frame["type"] == "assistant" and frame["text"] == "It's 6 PM.":
                    break
            assert "wake" in seen_types and "assistant" in seen_types

            # Push-to-talk still works cleanly while wake mode is enabled
            ptt = client.post("/api/voice/listen?speak=false")
            assert ptt.status_code == 200 and ptt.json()["reply"] == "It's 6 PM."
            assert client.get("/api/health").json()["wake_enabled"] is True

            # Turn wake mode off cleanly
            off = client.post("/api/wake", json={"enabled": False})
            assert off.status_code == 200 and off.json()["enabled"] is False

    app_no_wake, _, _ = _make_app(tmp_path, enable_default_voice=False)
    with TestClient(app_no_wake) as client:
        assert client.post("/api/wake", json={"enabled": True}).status_code == 503


def test_default_controller_factory_uses_create_tts(monkeypatch, tmp_path):
    from assistant.config import TTSSettings
    from assistant.server import _default_controller_factory

    seen: list[str] = []

    class DummyTTS:
        def synthesize(self, text: str):
            return np.ones(4, dtype=np.float32), 22050

    monkeypatch.setattr("assistant.tts.create_tts", lambda tts_cfg: (seen.append(tts_cfg.engine), DummyTTS())[1])
    cfg = Settings(
        tts=TTSSettings(engine="supertonic"),
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "r.json")),
    )
    ctrl = _default_controller_factory(cfg)
    try:
        assert seen == ["supertonic"]
        assert ctrl.muted is False
    finally:
        ctrl.close()


def test_voice_capture_uses_create_stt_and_closes_on_switch(monkeypatch):
    from assistant.config import STTSettings
    from assistant.server import _VoiceCapture

    created: list[str] = []
    closed: list[str] = []

    class DummySTT:
        def __init__(self, engine: str) -> None:
            self.engine = engine

        def transcribe(self, audio):
            return ""

        def close(self) -> None:
            closed.append(self.engine)

    monkeypatch.setattr("assistant.vad.SileroVAD", lambda path, threshold: object())
    monkeypatch.setattr(
        "assistant.stt.create_stt",
        lambda stt_cfg: (created.append(stt_cfg.engine), DummySTT(stt_cfg.engine))[1],
    )

    vc = _VoiceCapture()
    cfg_w = Settings(stt=STTSettings(engine="whisper"))
    cfg_m = Settings(stt=STTSettings(engine="moonshine"))

    vc._ensure_loaded(cfg_w)
    vc._ensure_loaded(cfg_w)  # cached
    assert created == ["whisper"] and closed == []

    vc._ensure_loaded(cfg_m)  # switches engine and closes old STT
    assert created == ["whisper", "moonshine"] and closed == ["whisper"]

    vc.close()
    assert closed == ["whisper", "moonshine"]


def test_wake_enabled_is_announced_before_the_wake_loop_speaks(tmp_path, monkeypatch):
    """Slows down the thread that enables wake mode, so a wrong order fails every time."""
    utterances = iter(["what time is it"])

    def fake_wake(ctrl, cfg, stop_event):
        text = next(utterances, "")
        if not text:
            stop_event.wait(timeout=2.0)
        return text

    real_start = threading.Thread.start

    def slow_start(thread):
        real_start(thread)
        if thread.name == "ui-wake":
            time.sleep(0.2)  # long enough for the wake loop to run a whole turn

    app, _, _ = _make_app(tmp_path, wake_runner=fake_wake)
    state = app.state.server
    sent: list[str] = []
    monkeypatch.setattr(state.hub, "broadcast_threadsafe", lambda p: sent.append(p["type"]))
    monkeypatch.setattr(threading.Thread, "start", slow_start)
    try:
        state.set_wake(True)
        assert "user" in sent  # the loop really did run during the pause
        assert sent.index("wake") < sent.index("user")
    finally:
        state.close()


def test_cnn_feedback_api_disabled_by_default_and_clears_on_delete_and_reload(tmp_path):
    app, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        # Off by default for normal users
        off = client.get("/api/cnn/feedback").json()
        assert off["enabled"] is False and off["count"] == 0 and off["entries"] == []

        # Enable via PATCH /api/config hot-reload
        patched = client.patch("/api/config", json={"intent_cnn": {"feedback_enabled": True}})
        assert patched.status_code == 200
        assert patched.json()["config"]["intent_cnn"]["feedback_enabled"] is True

        # Send a vague/unknown utterance -> captured in RAM
        client.post("/api/chat", json={"text": "explain quantum entanglement", "speak": False})
        fb = client.get("/api/cnn/feedback").json()
        assert fb["enabled"] is True
        assert fb["count"] == 1
        assert fb["entries"][0]["text"] == "explain quantum entanglement"
        assert fb["entries"][0]["reason"] == "unknown"

        # DELETE clears the session log cleanly
        cleared = client.delete("/api/cnn/feedback").json()
        assert cleared == {"enabled": True, "cleared": 1}
        assert client.get("/api/cnn/feedback").json()["count"] == 0


@pytest.mark.parametrize("origin, allowed", [
    ("http://127.0.0.1:8765", True),
    ("http://localhost:5173", True),
    ("tauri://localhost", True),
    ("http://tauri.localhost", True),
    ("https://tauri.localhost", True),
    ("https://evil.example.com", False),
    ("http://tauri.localhost.evil.com", False),
])
def test_cors_allows_localhost_and_tauri_origins_only(tmp_path, origin, allowed):
    app, _, _ = _make_app(tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/health", headers={"Origin": origin})
        assert resp.status_code == 200
        acao = resp.headers.get("access-control-allow-origin")
        assert (acao == origin) is allowed


def test_assistant_rich_weather_card_propagates_through_http_and_history(tmp_path):
    sample_card = {
        "kind": "weather",
        "day": "today",
        "location": "Mumbai",
        "temperature": 26,
        "feels_like": 27,
        "high": 32,
        "low": 22,
        "condition": "clear skies",
        "scene": "clear_day",
        "is_day": True,
        "humidity": 65,
        "wind_speed": 10.0,
        "code": 0,
    }
    cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "reminders.json")),
    )

    def controller_factory(settings: Settings) -> AssistantController:
        def runtime_factory(notify, s):
            d = Dispatcher()
            timers = TimerManager(on_fire=notify)
            reminders = ReminderService(s.tools.reminders.path, on_fire=notify)
            d.register(
                "get_weather",
                lambda slots: ToolResult(True, "In Mumbai it's 26 degrees with clear skies.", {"card": sample_card}),
            )
            return ToolRuntime(dispatcher=d, timers=timers, reminders=reminders)

        return AssistantController(settings, speaker=None, runtime_factory=runtime_factory)

    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=controller_factory,
        enable_default_voice=False,
    )
    with TestClient(app) as client:
        resp = client.post("/api/chat", json={"text": "what's the weather in Mumbai", "speak": False})
        assert resp.status_code == 200
        body = resp.json()
        assert body["card"] == sample_card

        hist = client.get("/api/history").json()["history"]
        assert hist[-1]["card"] == sample_card


def test_pronounce_endpoint_plays_audio_clip_and_falls_back_to_tts_when_muted(tmp_path, monkeypatch):
    played_clips: list[int] = []
    app, _, created = _make_app(tmp_path, player=lambda samples, rate: played_clips.append(len(samples)))
    with TestClient(app) as client:
        # Even when SOUND: OFF (muted), explicit Play button still plays!
        created[0].set_muted(True)

        # 1. Remote audio clip succeeds via backend PyAV decode
        monkeypatch.setattr(
            "assistant.tools.dictionary.fetch_pronunciation_audio",
            lambda url: (np.ones(32, dtype=np.float32), 24_000),
        )
        res = client.post(
            "/api/audio/pronounce",
            json={"word": "love", "audio": "https://api.dictionaryapi.dev/media/sounds/en/love-us.mp3"},
        )
        assert res.status_code == 200 and res.json() == {"played": True, "source": "audio"}
        assert played_clips == [32]

        # 2. Remote audio fails/missing -> falls back to local TTS seamlessly
        monkeypatch.setattr("assistant.tools.dictionary.fetch_pronunciation_audio", lambda url: None)
        res2 = client.post("/api/audio/pronounce", json={"word": "love", "audio": ""})
        assert res2.status_code == 200 and res2.json() == {"played": True, "source": "tts"}
        assert played_clips == [32, 8]


def test_music_action_timer_cancel_and_status_cards(tmp_path):
    from assistant.tools.music import MusicControl, TrackInfo
    from assistant.tools.system_status import SystemStatus

    class _FakeMusic:
        def __init__(self) -> None:
            self.playing = True
            self.index = 0
            self.tracks = [("Get Lucky", "Daft Punk"), ("Instant Crush", "Daft Punk")]

        def play(self) -> None:
            self.playing = True

        def pause(self) -> None:
            self.playing = False

        def next_track(self) -> None:
            self.index = (self.index + 1) % len(self.tracks)

        def previous_track(self) -> None:
            self.index = (self.index - 1) % len(self.tracks)

        def now_playing(self):
            title, artist = self.tracks[self.index]
            return TrackInfo(title, artist, "Playing" if self.playing else "Paused")

    cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "reminders.json")),
    )
    fake_music = _FakeMusic()

    def controller_factory(settings: Settings) -> AssistantController:
        def runtime_factory(notify, s):
            d = Dispatcher()
            timers = TimerManager(on_fire=notify)
            reminders = ReminderService(s.tools.reminders.path, on_fire=notify)
            music = MusicControl(fake_music)
            status_tool = SystemStatus(stats=lambda: {
                "battery_percent": 82.0, "plugged_in": True,
                "cpu_percent": 27.4, "memory_percent": 54.0, "memory_free_gb": 7.2,
                "disk_percent": 41.0, "disk_free_gb": 180.0,
            })
            d.register("set_timer", timers.set_timer)
            d.register("list_timers", timers.list_timers)
            d.register("cancel_timer", timers.cancel_timer)
            d.register("play_music", music.play_music)
            d.register("pause_music", music.pause_music)
            d.register("next_track", music.next_track)
            d.register("previous_track", music.previous_track)
            d.register("now_playing", music.now_playing)
            d.register("system_status", status_tool.system_status)
            return ToolRuntime(dispatcher=d, timers=timers, reminders=reminders)

        return AssistantController(settings, speaker=None, runtime_factory=runtime_factory)

    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=controller_factory,
        enable_default_voice=False,
    )
    with TestClient(app) as client:
        # 1. Music card + inline pause/next actions
        np_res = client.post("/api/chat", json={"text": "what's playing", "speak": False}).json()
        assert np_res["card"] == {
            "kind": "music", "title": "Get Lucky", "artist": "Daft Punk", "status": "playing",
        }
        paused = client.post("/api/music/action", json={"action": "pause"}).json()
        assert paused["ok"] and paused["card"]["status"] == "paused"
        skipped = client.post("/api/music/action", json={"action": "next"}).json()
        assert skipped["ok"] and skipped["card"]["title"] == "Instant Crush"

        # 2. System status card
        st_res = client.post("/api/chat", json={"text": "how's my battery", "speak": False}).json()
        assert st_res["card"]["kind"] == "system_status"
        assert st_res["card"]["focus"] == "battery"
        assert st_res["card"]["battery_percent"] == 82

        # 3. Live timer card + inline cancel endpoint
        tm_res = client.post("/api/chat", json={"text": "set a timer for 5 minutes", "speak": False}).json()
        assert tm_res["card"]["kind"] == "timer"
        assert tm_res["card"]["timers"][0]["total_seconds"] == 300
        assert tm_res["card"]["timers"][0]["ends_at"] > 0

        cancelled = client.post("/api/timer/cancel", json={"which": "5 minutes"}).json()
        assert cancelled["ok"] and "Cancelled" in cancelled["message"]
