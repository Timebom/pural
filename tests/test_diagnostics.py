import json

from assistant.config import (
    AudioSettings,
    CalendarSettings,
    IntentCNNSettings,
    KokoroSettings,
    LLMSettings,
    MoonshineSettings,
    PhononSettings,
    PowerSettings,
    RemindersSettings,
    Settings,
    STTSettings,
    SupertonicSettings,
    ToolsSettings,
    TTSSettings,
    VADSettings,
)
from assistant.diagnostics import CheckResult, Probes, format_report, run_diagnostics


class _StubBackend:
    pass


DEVICES = [
    {"index": 0, "name": "Built-in Mic", "inputs": 1, "outputs": 0,
     "is_default_input": True, "is_default_output": False},
    {"index": 1, "name": "Built-in Speakers", "inputs": 0, "outputs": 2,
     "is_default_input": False, "is_default_output": True},
]


def _by_name(results: list[CheckResult]) -> dict[str, CheckResult]:
    return {r.name: r for r in results}


def _healthy_settings(tmp_path) -> Settings:
    vad = tmp_path / "silero.onnx"
    vad.write_bytes(b"vad")
    tts = tmp_path / "voice.onnx"
    tts.write_bytes(b"tts")
    whisper_dir = tmp_path / "whisper"
    whisper_dir.mkdir(exist_ok=True)
    (whisper_dir / "model.bin").write_bytes(b"w")
    cal_dir = tmp_path / "calendars"
    cal_dir.mkdir(exist_ok=True)
    (cal_dir / "personal.ics").write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    rem_file = tmp_path / "reminders.json"
    rem_file.write_text(json.dumps([
        {"id": "1", "task": "milk", "due": 1, "status": "pending"},
        {"id": "2", "task": "done", "due": 1, "status": "done"},
        {"id": "3", "task": "wake", "due": 1, "status": "pending", "kind": "alarm"},
    ]), encoding="utf-8")
    return Settings(
        vad=VADSettings(path=vad),
        tts=TTSSettings(path=tts),
        stt=STTSettings(download_root=whisper_dir),
        llm=LLMSettings(enabled=True, backend="lmstudio"),
        tools=ToolsSettings(
            online=True,
            reminders=RemindersSettings(path=rem_file),
            calendar=CalendarSettings(path=cal_dir),
            power=PowerSettings(enabled=True, dry_run=True),
        ),
    )


def _healthy_probes() -> Probes:
    return Probes(
        volume_backend=_StubBackend,
        music_backend=_StubBackend,
        power_backend=_StubBackend,
        app_backend=_StubBackend,
        clipboard_backend=_StubBackend,
        llm_check=lambda cfg: (None, "llama-3.2-3b-instruct"),
        audio_devices=lambda: DEVICES,
        has_module=lambda name: True,
        battery_present=lambda: True,
    )


def test_all_green_diagnostics(tmp_path):
    results = run_diagnostics(_healthy_settings(tmp_path), config_path=tmp_path / "cfg.yaml",
                              probes=_healthy_probes())
    assert all(r.status == "ok" for r in results), results
    by_name = _by_name(results)
    assert "llama-3.2-3b-instruct" in by_name["Backend"].detail
    assert "1 pending reminders, 1 pending alarms" in by_name["Reminders & Alarms"].detail
    assert "1 .ics file(s)" in by_name["Calendar"].detail
    assert "battery sensor detected" in by_name["System status"].detail
    assert "dry_run=True" in by_name["Power"].detail


def test_disabled_features_report_off(tmp_path):
    cfg = Settings(
        llm=LLMSettings(enabled=False),
        tools=ToolsSettings(
            online=False,
            reminders=RemindersSettings(path=tmp_path / "missing.json"),
            calendar=CalendarSettings(path=tmp_path / "empty_cal"),
            power=PowerSettings(enabled=False),
        ),
    )
    by_name = _by_name(run_diagnostics(cfg, probes=_healthy_probes()))
    assert by_name["Backend"].status == "off"
    assert by_name["Power"].status == "off"
    assert by_name["Weather"].status == "off"
    assert by_name["Web search"].status == "off"
    assert by_name["Reminders & Alarms"].status == "ok"
    assert by_name["Calendar"].status == "warn"


def test_missing_models_modules_and_unreachable_llm_report_fail(tmp_path):
    corrupt = tmp_path / "bad.json"
    corrupt.write_text("{not json", encoding="utf-8")
    cfg = Settings(
        vad=VADSettings(path=tmp_path / "no_vad.onnx"),
        tts=TTSSettings(path=tmp_path / "no_tts.onnx"),
        stt=STTSettings(download_root=tmp_path / "no_whisper"),
        llm=LLMSettings(enabled=True, backend="ollama"),
        tools=ToolsSettings(online=True, reminders=RemindersSettings(path=corrupt)),
    )
    probes = Probes(
        volume_backend=lambda: None,
        music_backend=lambda: None,
        power_backend=lambda: None,
        llm_check=lambda c: ("can't reach Ollama", c.model),
        audio_devices=lambda: (_ for _ in ()).throw(OSError("PortAudio missing")),
        has_module=lambda name: False,
        battery_present=lambda: None,
    )
    by_name = _by_name(run_diagnostics(cfg, probes=probes))
    for name in ("Devices", "Silero VAD", "Piper TTS", "Whisper STT", "Wake word",
                 "Backend", "System status", "Reminders & Alarms", "Weather", "Web search"):
        assert by_name[name].status == "fail", f"{name}: {by_name[name]}"
    for name in ("Volume", "Music", "Power"):
        assert by_name[name].status == "warn", f"{name}: {by_name[name]}"


def test_audio_explicit_input_device_and_missing_default_mic(tmp_path):
    cfg_ok = _healthy_settings(tmp_path).model_copy(update={"audio": AudioSettings(input_device=0)})
    assert _by_name(run_diagnostics(cfg_ok, probes=_healthy_probes()))["Devices"].status == "ok"

    # Index 1 is speakers-only (inputs=0) -> fail
    cfg_bad = _healthy_settings(tmp_path).model_copy(update={"audio": AudioSettings(input_device=1)})
    assert _by_name(run_diagnostics(cfg_bad, probes=_healthy_probes()))["Devices"].status == "fail"

    # Speakers only, no default input -> warn
    probes_no_mic = Probes(**{**_healthy_probes().__dict__, "audio_devices": lambda: [DEVICES[1]]})
    assert _by_name(run_diagnostics(_healthy_settings(tmp_path), probes=probes_no_mic))["Devices"].status == "warn"


def test_single_ics_file_and_dry_run_power_without_os_backend(tmp_path):
    ics = tmp_path / "solo.ics"
    ics.write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
    cfg = _healthy_settings(tmp_path).model_copy(
        update={"tools": _healthy_settings(tmp_path).tools.model_copy(
            update={"calendar": CalendarSettings(path=ics)}
        )}
    )
    probes = Probes(**{**_healthy_probes().__dict__, "power_backend": lambda: None})
    by_name = _by_name(run_diagnostics(cfg, probes=probes))
    assert by_name["Calendar"].status == "ok" and str(ics) in by_name["Calendar"].detail
    assert by_name["Power"].status == "warn" and "dry_run=True" in by_name["Power"].detail


def test_format_report_groups_and_summarizes():
    items = [
        CheckResult("Environment", "Platform", "ok", "Linux"),
        CheckResult("LLM", "Backend", "off", "disabled"),
        CheckResult("Tools", "Calendar", "warn", "no .ics files"),
        CheckResult("Models", "Piper TTS", "fail", "missing"),
    ]
    text = format_report(items)
    assert "Environment:" in text
    assert "[OK]   Platform" in text
    assert "[OFF]  Backend" in text
    assert "[WARN] Calendar" in text
    assert "[FAIL] Piper TTS" in text
    assert text.endswith("Summary: 1 ok, 1 warn, 1 fail, 1 off")


def test_diagnostics_checks_selected_tts_engine(tmp_path):
    # Kokoro: missing files -> fail; both files present -> ok
    km, kv = tmp_path / "kokoro.onnx", tmp_path / "voices.bin"
    cfg_kokoro = _healthy_settings(tmp_path).model_copy(
        update={"tts": TTSSettings(engine="kokoro", kokoro=KokoroSettings(model=km, voices=kv))}
    )
    assert _by_name(run_diagnostics(cfg_kokoro, probes=_healthy_probes()))["Kokoro TTS"].status == "fail"
    km.write_bytes(b"m")
    kv.write_bytes(b"v")
    assert _by_name(run_diagnostics(cfg_kokoro, probes=_healthy_probes()))["Kokoro TTS"].status == "ok"

    # Supertonic: empty dir -> warn; populated dir -> ok; missing package -> fail
    st_dir = tmp_path / "st"
    cfg_st = _healthy_settings(tmp_path).model_copy(
        update={"tts": TTSSettings(engine="supertonic", supertonic=SupertonicSettings(model_dir=str(st_dir)))}
    )
    assert _by_name(run_diagnostics(cfg_st, probes=_healthy_probes()))["Supertonic TTS"].status == "warn"
    st_dir.mkdir()
    (st_dir / "model.onnx").write_bytes(b"s")
    assert _by_name(run_diagnostics(cfg_st, probes=_healthy_probes()))["Supertonic TTS"].status == "ok"
    no_st = Probes(**{**_healthy_probes().__dict__, "has_module": lambda n: n != "supertonic"})
    assert _by_name(run_diagnostics(cfg_st, probes=no_st))["Supertonic TTS"].status == "fail"

    # Phonon: default HF Hub -> ok; missing explicit local path -> fail; existing dir -> ok
    cfg_ph_default = _healthy_settings(tmp_path).model_copy(
        update={"tts": TTSSettings(engine="phonon")}
    )
    assert _by_name(run_diagnostics(cfg_ph_default, probes=_healthy_probes()))["Phonon TTS"].status == "ok"

    ph_dir = tmp_path / "ph"
    cfg_ph = _healthy_settings(tmp_path).model_copy(
        update={"tts": TTSSettings(engine="phonon", phonon=PhononSettings(model=str(ph_dir)))}
    )
    assert _by_name(run_diagnostics(cfg_ph, probes=_healthy_probes()))["Phonon TTS"].status == "fail"
    ph_dir.mkdir()
    assert _by_name(run_diagnostics(cfg_ph, probes=_healthy_probes()))["Phonon TTS"].status == "ok"


def test_diagnostics_checks_selected_stt_engine(tmp_path):
    ms_dir = tmp_path / "moonshine"
    cfg_ms = _healthy_settings(tmp_path).model_copy(
        update={"stt": STTSettings(engine="moonshine", moonshine=MoonshineSettings(download_root=ms_dir))}
    )
    assert _by_name(run_diagnostics(cfg_ms, probes=_healthy_probes()))["Moonshine STT"].status == "warn"
    ms_dir.mkdir()
    (ms_dir / "model.ort").write_bytes(b"m")
    assert _by_name(run_diagnostics(cfg_ms, probes=_healthy_probes()))["Moonshine STT"].status == "ok"
    no_ms = Probes(**{**_healthy_probes().__dict__, "has_module": lambda n: n != "moonshine_voice"})
    assert _by_name(run_diagnostics(cfg_ms, probes=no_ms))["Moonshine STT"].status == "fail"


def test_diagnostics_checks_intent_cnn(tmp_path):
    cfg_default = _healthy_settings(tmp_path)
    cnn_ok = _by_name(run_diagnostics(cfg_default, probes=_healthy_probes()))["Intent CNN"]
    assert cnn_ok.status == "ok" and "bundled" in cnn_ok.detail

    cfg_off = cfg_default.model_copy(update={"intent_cnn": IntentCNNSettings(enabled=False)})
    assert _by_name(run_diagnostics(cfg_off, probes=_healthy_probes()))["Intent CNN"].status == "off"

    cfg_missing = cfg_default.model_copy(
        update={"intent_cnn": IntentCNNSettings(enabled=True, path=tmp_path / "missing.npz")}
    )
    cnn_warn = _by_name(run_diagnostics(cfg_missing, probes=_healthy_probes()))["Intent CNN"]
    assert cnn_warn.status == "warn" and "rules-only fallback" in cnn_warn.detail
