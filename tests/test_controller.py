import threading
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from assistant import audio

from assistant.config import LLMSettings, RemindersSettings, Settings, ToolsSettings
from assistant.controller import AssistantController, AssistantEvent
from assistant.core.dispatcher import Dispatcher
from assistant.interfaces import FollowUp, ToolResult
from assistant.llm.base import LLMError
from assistant.llm.factory import list_available_models
from assistant.llm.lmstudio_backend import LMStudioBackend
from assistant.llm.ollama_backend import OllamaBackend
from assistant.runtime import ToolRuntime
from assistant.speaker import Speaker
from assistant.tools.reminders import ReminderService
from assistant.tools.timer import TimerManager


class FakeTTS:
    def __init__(self, fail: bool = False, empty: bool = False) -> None:
        self.spoken: list[str] = []
        self._fail = fail
        self._empty = empty

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        self.spoken.append(text)
        if self._fail:
            raise RuntimeError("piper crashed")
        if self._empty:
            return np.zeros(0, dtype=np.float32), 22050
        return np.ones(16, dtype=np.float32), 22050


# ---- Speaker hardening ------------------------------------------------------

def test_speaker_plays_skips_blank_and_respects_mute():
    played: list[int] = []
    tts = FakeTTS()
    speaker = Speaker(tts, player=lambda samples, rate: played.append(len(samples)))

    assert speaker.say("Hello") is True
    assert tts.spoken == ["Hello"] and played == [16]

    assert speaker.say("   ") is False
    assert len(tts.spoken) == 1

    speaker.muted = True
    assert speaker.say("Should stay quiet") is False
    assert len(tts.spoken) == 1


def test_speaker_survives_synthesis_playback_and_empty_audio():
    assert Speaker(FakeTTS(fail=True), player=lambda s, r: None).say("hi") is False
    assert Speaker(FakeTTS(empty=True), player=lambda s, r: (_ for _ in ()).throw(AssertionError())).say("hi") is False

    def broken_play(samples, rate):
        raise OSError("device busy")

    assert Speaker(FakeTTS(), player=broken_play).say("hi") is False


def test_audio_play_chunks_and_aborts_on_stop_event(monkeypatch):
    writes: list[int] = []
    aborted: list[bool] = []
    stop_ev = threading.Event()

    class FakeStream:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def write(self, chunk):
            writes.append(len(chunk))
            if len(writes) == 2:
                stop_ev.set()
            return False

        def abort(self):
            aborted.append(True)

    monkeypatch.setattr(audio.sd, "OutputStream", FakeStream)
    samples = np.ones(16_000, dtype=np.float32)  # 1 second -> ~11 chunks of 100 ms with padding
    finished = audio.play(samples, 16_000, stop_event=stop_ev, chunk_seconds=0.1)
    assert finished is False
    assert len(writes) == 2 and aborted == [True]

    writes.clear()
    aborted.clear()
    assert audio.play(samples, 16_000, stop_event=threading.Event(), chunk_seconds=0.1) is True
    assert len(writes) >= 10 and aborted == []


def test_speaker_and_controller_stop_interrupts_active_speech(tmp_path):
    started = threading.Event()
    interrupted = threading.Event()

    def slow_player(samples, rate, stop_event=None):
        started.set()
        if stop_event is not None and stop_event.wait(timeout=2.0):
            interrupted.set()
            return False
        return True

    speaker = Speaker(FakeTTS(), player=slow_player)
    ctrl, _ = _make_controller(tmp_path, speaker=speaker)
    result_holder: list[bool] = []

    def run_turn():
        ctrl.handle_text("what time is it")
        result_holder.append(True)

    try:
        t = threading.Thread(target=run_turn)
        t.start()
        assert started.wait(timeout=2.0)
        assert speaker.speaking is True
        assert ctrl.stop_speaking() is True
        assert interrupted.wait(timeout=2.0)
        t.join(timeout=2.0)
        assert result_holder == [True]
        assert speaker.speaking is False
        assert ctrl.state == "idle"
    finally:
        ctrl.close()


# ---- LLM list_models --------------------------------------------------------

def test_lmstudio_list_models_and_errors():
    ok_client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"data": [{"id": "llama-3.2-3b-instruct"}, {"id": "phi-4-mini"}]})
    ))
    assert LMStudioBackend(client=ok_client).list_models() == ["llama-3.2-3b-instruct", "phi-4-mini"]

    down_client = httpx.Client(transport=httpx.MockTransport(
        lambda req: (_ for _ in ()).throw(httpx.ConnectError("refused"))
    ))
    with pytest.raises(LLMError, match="can't reach LM Studio"):
        LMStudioBackend(client=down_client).list_models()


def test_ollama_list_models_and_factory_helper(monkeypatch):
    backend = OllamaBackend("llama3.2")
    monkeypatch.setattr(
        backend._client,
        "list",
        lambda: SimpleNamespace(models=[
            SimpleNamespace(model="llama3.2:3b"),
            SimpleNamespace(model="phi4-mini:3.8b"),
            SimpleNamespace(model=None),
        ]),
    )
    assert backend.list_models() == ["llama3.2:3b", "phi4-mini:3.8b"]

    monkeypatch.setattr(
        backend._client,
        "list",
        lambda: (_ for _ in ()).throw(httpx.ConnectError("refused")),
    )
    with pytest.raises(LLMError, match="refused"):
        backend.list_models()

    monkeypatch.setattr("assistant.llm.factory.create_backend", lambda cfg: SimpleNamespace(
        list_models=lambda: ["m1", "m2"]
    ))
    assert list_available_models(LLMSettings(backend="lmstudio")) == ["m1", "m2"]


# ---- AssistantController ----------------------------------------------------

def _make_controller(tmp_path, *, speaker=None, after_log=None):
    cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(reminders=RemindersSettings(path=tmp_path / "reminders.json")),
    )
    delivered_holder: list = []

    def runtime_factory(notify, settings):
        delivered_holder.append(notify)
        d = Dispatcher()
        timers = TimerManager(on_fire=notify)
        reminders = ReminderService(settings.tools.reminders.path, on_fire=notify)
        d.register("set_timer", timers.set_timer)
        d.register("get_time", lambda slots: ToolResult(True, "It's 5 PM."))
        d.register("shutdown", lambda slots: (
            ToolResult(False, "Are you sure?", follow_up=FollowUp("shutdown", "confirm"))
            if "confirm" not in slots
            else ToolResult(True, "Shutting down now.", after=lambda: after_log.append("after"))
        ))
        return ToolRuntime(dispatcher=d, timers=timers, reminders=reminders)

    ctrl = AssistantController(cfg, speaker=speaker, runtime_factory=runtime_factory)
    return ctrl, delivered_holder[0]


def test_controller_emits_events_and_runs_after_hook_after_speech(tmp_path):
    order: list[str] = []
    tts = FakeTTS()
    speaker = Speaker(tts, player=lambda s, r: order.append("played"))
    ctrl, _ = _make_controller(tmp_path, speaker=speaker, after_log=order)
    events: list[AssistantEvent] = []
    ctrl.subscribe(events.append)

    try:
        ask = ctrl.handle_text("shut down")
        assert ask.awaiting_answer is True
        assert ctrl.state == "idle"

        events.clear()
        order.clear()
        confirm = ctrl.handle_text("yes")
        assert confirm.text == "Shutting down now."
        assert order == ["played", "after"]
        assert [(e.kind, e.state, e.text) for e in events] == [
            ("user", None, "yes"),
            ("state", "thinking", ""),
            ("assistant", None, "Shutting down now."),
            ("state", "speaking", ""),
            ("state", "idle", ""),
        ]
    finally:
        ctrl.close()


def test_controller_returns_to_idle_when_headless_or_muted(tmp_path):
    ctrl, _ = _make_controller(tmp_path, speaker=None)
    try:
        assert ctrl.muted is True
        reply = ctrl.handle_text("what time is it")
        assert reply.text == "It's 5 PM."
        assert ctrl.state == "idle"
    finally:
        ctrl.close()

    tts = FakeTTS()
    speaker = Speaker(tts, player=lambda s, r: None)
    ctrl2, _ = _make_controller(tmp_path, speaker=speaker)
    try:
        ctrl2.set_muted(True)
        assert ctrl2.muted is True
        ctrl2.handle_text("what time is it")
        assert ctrl2.state == "idle" and tts.spoken == []
    finally:
        ctrl2.close()


def test_controller_queues_announcements_during_recording_and_flushes(tmp_path):
    tts = FakeTTS()
    speaker = Speaker(tts, player=lambda s, r: None)
    ctrl, notify = _make_controller(tmp_path, speaker=speaker)
    events: list[AssistantEvent] = []
    ctrl.subscribe(events.append)

    try:
        with ctrl.recording():
            notify("Your timer is done.")
            assert ctrl.pending_announcements() is True
            assert tts.spoken == []

        flushed = ctrl.flush_announcements()
        assert flushed == ["Your timer is done."]
        assert tts.spoken == ["Your timer is done."]
        assert any(e.kind == "announcement" and e.text == "Your timer is done." for e in events)
        assert ctrl.state == "idle"
    finally:
        ctrl.close()


def test_controller_isolates_failing_subscribers_and_drains_on_close(tmp_path):
    ctrl, notify = _make_controller(tmp_path, speaker=None)
    seen: list[AssistantEvent] = []

    def bad_listener(event):
        raise RuntimeError("broken UI socket")

    ctrl.subscribe(bad_listener)
    unsub = ctrl.subscribe(seen.append)

    ctrl.handle_text("what time is it")
    assert any(e.kind == "assistant" for e in seen)

    seen.clear()
    unsub()
    ctrl.handle_text("what time is it")
    assert seen == []

    with ctrl.recording():
        notify("Unspoken reminder.")
    leftover = ctrl.close()
    assert leftover == ["Unspoken reminder."]
    assert ctrl.close() == []  # idempotent
