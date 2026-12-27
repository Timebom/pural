import importlib.util
import json
import platform
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from assistant.config import LLMSettings, Settings
from assistant.tools.apps import get_backend as get_app_backend
from assistant.tools.clipboard import get_backend as get_clipboard_backend
from assistant.tools.music import get_backend as get_music_backend
from assistant.tools.power import get_backend as get_power_backend
from assistant.tools.volume import get_backend as get_volume_backend

Status = Literal["ok", "warn", "fail", "off"]

_TAGS: dict[Status, str] = {
    "ok": "[OK]  ",
    "warn": "[WARN]",
    "fail": "[FAIL]",
    "off": "[OFF] ",
}


@dataclass(frozen=True)
class CheckResult:
    group: str
    name: str
    status: Status
    detail: str


def _default_has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _default_audio_devices() -> list[dict]:
    from assistant.audio import list_devices
    return list_devices()


def _default_llm_check(cfg: LLMSettings) -> tuple[str | None, str]:
    from assistant.llm.factory import create_backend
    backend = create_backend(cfg)
    problem = backend.check()
    resolved_model = getattr(backend, "model", cfg.model) or cfg.model
    return problem, resolved_model


def _default_battery_present() -> bool | None:
    try:
        import psutil
    except ImportError:
        return None
    if not hasattr(psutil, "sensors_battery"):
        return False
    try:
        return psutil.sensors_battery() is not None
    except OSError:
        return False


@dataclass(frozen=True)
class Probes:
    """Injectable OS/runtime probes so diagnostics are 100% unit-testable."""

    volume_backend: Callable[[], Any] = get_volume_backend
    music_backend: Callable[[], Any] = get_music_backend
    power_backend: Callable[[], Any] = get_power_backend
    app_backend: Callable[[], Any] = get_app_backend
    clipboard_backend: Callable[[], Any] = get_clipboard_backend
    llm_check: Callable[[LLMSettings], tuple[str | None, str]] = _default_llm_check
    audio_devices: Callable[[], list[dict]] = _default_audio_devices
    has_module: Callable[[str], bool] = _default_has_module
    battery_present: Callable[[], bool | None] = _default_battery_present


def _check_config_source(config_path: str | Path | None) -> CheckResult:
    if config_path is not None:
        return CheckResult("Environment", "Config", "ok", str(Path(config_path).expanduser()))
    default_file = Path.home() / ".assistant" / "config.yaml"
    if default_file.exists():
        return CheckResult("Environment", "Config", "ok", str(default_file))
    return CheckResult("Environment", "Config", "ok", "built-in defaults (no config.yaml)")


def _check_audio(cfg: Settings, probes: Probes) -> CheckResult:
    try:
        devices = probes.audio_devices()
    except Exception as e:
        return CheckResult("Audio", "Devices", "fail", f"could not query audio devices: {e}")

    if not devices:
        return CheckResult("Audio", "Devices", "fail", "no audio devices found")

    if cfg.audio.input_device is not None:
        selected = next((d for d in devices if d["index"] == cfg.audio.input_device), None)
        if selected is None or selected.get("inputs", 0) <= 0:
            return CheckResult(
                "Audio",
                "Devices",
                "fail",
                f"configured input_device={cfg.audio.input_device} not found or has no inputs",
            )
        in_name = selected["name"]
    else:
        default_in = next((d for d in devices if d.get("is_default_input")), None)
        in_name = default_in["name"] if default_in else None

    default_out = next((d for d in devices if d.get("is_default_output")), None)
    out_name = default_out["name"] if default_out else None

    if in_name and out_name:
        return CheckResult("Audio", "Devices", "ok", f"in={in_name} | out={out_name}")
    missing = "input" if not in_name else "output"
    return CheckResult(
        "Audio",
        "Devices",
        "warn",
        f"no default {missing} device (in={in_name or 'none'} | out={out_name or 'none'})",
    )


def _check_tts(cfg: Settings, probes: Probes) -> CheckResult:
    engine = cfg.tts.engine
    if engine == "piper":
        if not probes.has_module("piper"):
            return CheckResult("Models", "Piper TTS", "fail", "piper-tts not installed")
        tts_path = cfg.tts.path.expanduser()
        if tts_path.is_file():
            return CheckResult("Models", "Piper TTS", "ok", str(tts_path))
        return CheckResult("Models", "Piper TTS", "fail", f"missing: {tts_path}")

    if engine == "phonon":
        if not probes.has_module("ptts"):
            return CheckResult("Models", "Phonon TTS", "fail", "ptts not installed")
        p = cfg.tts.phonon
        model_spec = p.model.strip()
        summary = f"voice={p.voice or 'default'}, quant={p.quant}"
        if not model_spec or model_spec.startswith("hf://"):
            return CheckResult("Models", "Phonon TTS", "ok", f"{summary}, model={model_spec or 'default (HF Hub)'}")
        model_path = Path(model_spec).expanduser()
        if model_path.exists():
            return CheckResult("Models", "Phonon TTS", "ok", f"{summary}, model={model_path}")
        return CheckResult("Models", "Phonon TTS", "fail", f"missing local model: {model_path}")

    if engine == "supertonic":
        if not probes.has_module("supertonic"):
            return CheckResult("Models", "Supertonic TTS", "fail", "supertonic not installed")
        s = cfg.tts.supertonic
        model_dir = Path(s.model_dir).expanduser()
        has_cache = model_dir.is_dir() and any(model_dir.iterdir())
        summary = f"voice={s.voice}, steps={s.steps}, speed={s.speed}"
        if has_cache:
            return CheckResult("Models", "Supertonic TTS", "ok", f"{summary}, cached in {model_dir}")
        return CheckResult("Models", "Supertonic TTS", "warn", f"{summary}, not yet cached in {model_dir}")

    if engine == "kokoro":
        if not probes.has_module("kokoro_onnx"):
            return CheckResult("Models", "Kokoro TTS", "fail", "kokoro-onnx not installed")
        k = cfg.tts.kokoro
        model, voices = k.model.expanduser(), k.voices.expanduser()
        missing = [str(p) for p in (model, voices) if not p.is_file()]
        if missing:
            return CheckResult("Models", "Kokoro TTS", "fail", f"missing: {', '.join(missing)}")
        return CheckResult("Models", "Kokoro TTS", "ok", f"voice={k.voice}, lang={k.lang}, model={model}")

    return CheckResult("Models", "TTS", "fail", f"unknown TTS engine: {engine}")


def _check_stt(cfg: Settings, probes: Probes) -> CheckResult:
    engine = cfg.stt.engine
    if engine == "whisper":
        if not probes.has_module("faster_whisper"):
            return CheckResult("Models", "Whisper STT", "fail", "faster-whisper not installed")
        root = cfg.stt.download_root.expanduser()
        has_cache = root.is_dir() and any(root.iterdir())
        summary = f"{cfg.stt.model} ({cfg.stt.device}/{cfg.stt.compute_type})"
        if has_cache:
            return CheckResult("Models", "Whisper STT", "ok", f"{summary}, cached in {root}")
        return CheckResult("Models", "Whisper STT", "warn", f"{summary}, not yet cached in {root}")

    if engine == "moonshine":
        if not probes.has_module("moonshine_voice"):
            return CheckResult("Models", "Moonshine STT", "fail", "moonshine-voice not installed")
        m = cfg.stt.moonshine
        root = m.download_root.expanduser()
        has_cache = root.is_dir() and any(root.iterdir())
        summary = f"model={m.model}"
        if has_cache:
            return CheckResult("Models", "Moonshine STT", "ok", f"{summary}, cached in {root}")
        return CheckResult("Models", "Moonshine STT", "warn", f"{summary}, not yet cached in {root}")

    return CheckResult("Models", "STT", "fail", f"unknown STT engine: {engine}")


def _check_intent_cnn(cfg: Settings) -> CheckResult:
    if not cfg.intent_cnn.enabled:
        return CheckResult("Models", "Intent CNN", "off", "disabled in config")
    from assistant.core.cnn_engine import resolve_model_path

    path = resolve_model_path(cfg.intent_cnn.path)
    if path.is_file():
        size_kb = path.stat().st_size / 1024.0
        source = "bundled" if cfg.intent_cnn.path is None else str(path)
        fb = ", session feedback=on" if cfg.intent_cnn.feedback_enabled else ""
        return CheckResult(
            "Models",
            "Intent CNN",
            "ok",
            f"{source} ({size_kb:.1f} KB, threshold={cfg.intent_cnn.threshold}{fb})",
        )
    return CheckResult("Models", "Intent CNN", "warn", f"missing: {path} (rules-only fallback)")


def _check_models(cfg: Settings, probes: Probes) -> list[CheckResult]:
    resolved = cfg.with_resolved_model_paths()
    models_root = resolved.models_dir
    results: list[CheckResult] = [
        CheckResult(
            "Models",
            "Models Dir",
            "ok",
            str(models_root) if models_root.is_dir() else f"{models_root} (not created yet)",
        ),
        _check_intent_cnn(resolved),
    ]

    vad_path = resolved.vad.path.expanduser()
    if vad_path.is_file():
        results.append(CheckResult("Models", "Silero VAD", "ok", str(vad_path)))
    else:
        results.append(CheckResult("Models", "Silero VAD", "fail", f"missing: {vad_path}"))

    results.append(_check_tts(resolved, probes))
    results.append(_check_stt(resolved, probes))

    if probes.has_module("openwakeword"):
        results.append(
            CheckResult(
                "Models",
                "Wake word",
                "ok",
                f"phrase={resolved.wake.phrase}, threshold={resolved.wake.threshold}",
            )
        )
    else:
        results.append(CheckResult("Models", "Wake word", "fail", "openwakeword not installed"))

    return results


def _check_llm(cfg: Settings, probes: Probes) -> CheckResult:
    if not cfg.llm.enabled:
        mode = "Mode A: rules + Intent CNN" if cfg.intent_cnn.enabled else "Mode A: rules only"
        return CheckResult("LLM", "Backend", "off", f"disabled in config ({mode})")
    try:
        problem, resolved_model = probes.llm_check(cfg.llm)
    except Exception as e:
        return CheckResult("LLM", "Backend", "fail", f"{cfg.llm.backend}: {e}")
    if problem:
        return CheckResult("LLM", "Backend", "fail", f"{cfg.llm.backend}: {problem}")
    model_label = resolved_model or "auto"
    return CheckResult(
        "LLM",
        "Backend",
        "ok",
        f"{cfg.llm.backend} at {cfg.llm.host} (model: {model_label})",
    )


def _check_reminders(path: Path) -> CheckResult:
    expanded = path.expanduser()
    if not expanded.exists():
        return CheckResult(
            "Tools",
            "Reminders & Alarms",
            "ok",
            f"{expanded} (will be created on first use)",
        )
    try:
        data = json.loads(expanded.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return CheckResult("Tools", "Reminders & Alarms", "fail", f"unreadable {expanded}: {e}")
    if not isinstance(data, list):
        return CheckResult("Tools", "Reminders & Alarms", "fail", f"invalid store format: {expanded}")
    pending_rem = sum(
        1 for item in data
        if isinstance(item, dict) and item.get("status") == "pending" and item.get("kind", "reminder") != "alarm"
    )
    pending_alarm = sum(
        1 for item in data
        if isinstance(item, dict) and item.get("status") == "pending" and item.get("kind") == "alarm"
    )
    return CheckResult(
        "Tools",
        "Reminders & Alarms",
        "ok",
        f"{expanded} ({pending_rem} pending reminders, {pending_alarm} pending alarms)",
    )


def _check_calendar(path: Path) -> CheckResult:
    expanded = path.expanduser()
    if expanded.is_file():
        return CheckResult("Tools", "Calendar", "ok", str(expanded))
    if expanded.is_dir():
        ics_files = sorted(f for f in expanded.glob("*.ics") if f.is_file())
        if ics_files:
            return CheckResult("Tools", "Calendar", "ok", f"{len(ics_files)} .ics file(s) in {expanded}")
    return CheckResult("Tools", "Calendar", "warn", f"no .ics files at {expanded}")


def _check_notes(path: Path) -> CheckResult:
    expanded = path.expanduser()
    if expanded.is_dir():
        count = sum(1 for f in expanded.glob("*.md") if f.is_file())
        return CheckResult("Tools", "Notes", "ok", f"{expanded} ({count} note{'' if count == 1 else 's'})")
    return CheckResult("Tools", "Notes", "ok", f"{expanded} (empty)")


def _check_files(roots: list[Path]) -> CheckResult:
    existing = [p.expanduser() for p in roots if p.expanduser().is_dir()]
    return CheckResult(
        "Tools",
        "File Finder",
        "ok",
        f"{len(existing)}/{len(roots)} search folder(s) ready",
    )


def _check_tools(cfg: Settings, probes: Probes) -> list[CheckResult]:
    results: list[CheckResult] = [
        CheckResult("Tools", "Core offline", "ok", "clock, calculator, jokes, timers"),
    ]

    vol = probes.volume_backend()
    if vol is not None:
        results.append(CheckResult("Tools", "Volume", "ok", type(vol).__name__))
    else:
        results.append(CheckResult("Tools", "Volume", "warn", "no supported volume backend on this system"))

    music = probes.music_backend()
    if music is not None:
        results.append(CheckResult("Tools", "Music", "ok", type(music).__name__))
    else:
        results.append(CheckResult("Tools", "Music", "warn", "no supported media backend on this system"))

    apps = probes.app_backend()
    if apps is not None:
        results.append(CheckResult("Tools", "App launcher", "ok", type(apps).__name__))
    else:
        results.append(CheckResult("Tools", "App launcher", "warn", "no supported app launcher on this system"))

    clip = probes.clipboard_backend()
    if clip is not None:
        detail = getattr(clip, "name", None) or type(clip).__name__
        results.append(CheckResult("Tools", "Clipboard", "ok", detail))
    else:
        results.append(
            CheckResult(
                "Tools",
                "Clipboard",
                "warn",
                "no native clipboard backend detected (install wl-clipboard or xclip on Linux)",
            )
        )

    if not cfg.tools.power.enabled:
        results.append(CheckResult("Tools", "Power", "off", "disabled in config"))
    else:
        power = probes.power_backend()
        if power is not None:
            results.append(
                CheckResult("Tools", "Power", "ok", f"{type(power).__name__} (dry_run={cfg.tools.power.dry_run})")
            )
        elif cfg.tools.power.dry_run:
            results.append(CheckResult("Tools", "Power", "warn", "no OS backend (dry_run=True only)"))
        else:
            results.append(CheckResult("Tools", "Power", "warn", "no supported power backend on this system"))

    battery = probes.battery_present()
    if battery is None:
        results.append(CheckResult("Tools", "System status", "fail", "psutil not installed"))
    else:
        sensor = "battery sensor detected" if battery else "no battery sensor"
        results.append(CheckResult("Tools", "System status", "ok", f"psutil ready ({sensor})"))

    results.append(_check_reminders(cfg.tools.reminders.path))
    results.append(_check_calendar(cfg.tools.calendar.path))
    results.append(_check_notes(cfg.tools.notes.path))
    results.append(_check_files(cfg.tools.files.roots))

    if not cfg.tools.online:
        results.append(CheckResult("Tools", "Weather", "off", "online tools disabled in config"))
        results.append(CheckResult("Tools", "Web search", "off", "online tools disabled in config"))
        results.append(CheckResult("Tools", "Dictionary", "off", "online tools disabled in config"))
    else:
        if probes.has_module("httpx"):
            loc = cfg.tools.weather.default_location or "ask each time"
            results.append(CheckResult("Tools", "Weather", "ok", f"Open-Meteo ready (default_location={loc})"))
            results.append(CheckResult("Tools", "Dictionary", "ok", "dictionaryapi.dev ready"))
        else:
            results.append(CheckResult("Tools", "Weather", "fail", "httpx not installed"))
            results.append(CheckResult("Tools", "Dictionary", "fail", "httpx not installed"))

        if probes.has_module("ddgs"):
            results.append(
                CheckResult(
                    "Tools",
                    "Web search",
                    "ok",
                    f"ddgs ready (backend={cfg.tools.search.backend}, region={cfg.tools.search.region})",
                )
            )
        else:
            results.append(CheckResult("Tools", "Web search", "fail", "ddgs not installed"))

    return results


def run_diagnostics(
    cfg: Settings,
    config_path: str | Path | None = None,
    probes: Probes | None = None,
) -> list[CheckResult]:
    """Run read-only readiness checks for environment, audio, models, LLM, and every tool."""
    active_probes = probes or Probes()
    results = [
        CheckResult(
            "Environment",
            "Platform",
            "ok",
            f"{platform.system()} {platform.release()} (Python {platform.python_version()})",
        ),
        _check_config_source(config_path),
        _check_audio(cfg, active_probes),
        *_check_models(cfg, active_probes),
        _check_llm(cfg, active_probes),
        *_check_tools(cfg, active_probes),
    ]
    return results


def format_report(results: list[CheckResult]) -> str:
    """Format diagnostic checks into a readable grouped terminal report."""
    lines: list[str] = []
    width = max((len(r.name) for r in results), default=10)
    current_group = ""
    for item in results:
        if item.group != current_group:
            if lines:
                lines.append("")
            lines.append(f"{item.group}:")
            current_group = item.group
        lines.append(f"  {_TAGS[item.status]} {item.name:<{width}}  {item.detail}")

    counts: dict[Status, int] = {"ok": 0, "warn": 0, "fail": 0, "off": 0}
    for item in results:
        counts[item.status] += 1
    lines.append("")
    lines.append(
        f"Summary: {counts['ok']} ok, {counts['warn']} warn, {counts['fail']} fail, {counts['off']} off"
    )
    return "\n".join(lines)
