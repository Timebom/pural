import argparse
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from assistant.config import ConfigError, Settings, load_settings

SILERO_VAD_URL = (
    "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
)
PIPER_ALBA_ONNX_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "en/en_GB/alba/medium/en_GB-alba-medium.onnx"
)
PIPER_ALBA_JSON_URL = f"{PIPER_ALBA_ONNX_URL}.json"
KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/voices-v1.0.bin"
)

TargetName = Literal[
    "vad", "piper", "kokoro", "wake", "whisper", "moonshine", "supertonic", "phonon"
]
CORE_TARGETS: tuple[TargetName, ...] = ("vad", "piper", "wake")
ALL_TARGETS: tuple[TargetName, ...] = (
    "vad", "piper", "kokoro", "wake", "whisper", "moonshine", "supertonic", "phonon"
)


@dataclass(frozen=True)
class DownloadAsset:
    name: str
    url: str
    dest: Path


class DownloadError(Exception):
    """A model file download or library pre-cache failed."""


def file_assets_for(cfg: Settings) -> dict[str, list[DownloadAsset]]:
    """Direct HTTP file assets resolved against the active Settings paths."""
    resolved = cfg.with_resolved_model_paths()
    piper_onnx = resolved.tts.path
    piper_json = Path(f"{piper_onnx}.json")
    return {
        "vad": [
            DownloadAsset("Silero VAD ONNX", SILERO_VAD_URL, resolved.vad.path),
        ],
        "piper": [
            DownloadAsset("Piper voice ONNX", PIPER_ALBA_ONNX_URL, piper_onnx),
            DownloadAsset("Piper voice JSON", PIPER_ALBA_JSON_URL, piper_json),
        ],
        "kokoro": [
            DownloadAsset("Kokoro 82M ONNX", KOKORO_MODEL_URL, resolved.tts.kokoro.model),
            DownloadAsset("Kokoro voices", KOKORO_VOICES_URL, resolved.tts.kokoro.voices),
        ],
    }


def download_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    client: httpx.Client | None = None,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> Literal["skipped", "downloaded"]:
    """Stream-download url atomically into dest. Cleans up partial files on failure."""
    target = Path(dest).expanduser()
    if target.is_file() and not force:
        return "skipped"

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.part")
    owns_client = client is None
    http = client or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0))
    try:
        with http.stream("GET", url) as resp:
            resp.raise_for_status()
            total_header = resp.headers.get("content-length")
            total = int(total_header) if total_header and total_header.isdigit() else None
            written = 0
            with tmp.open("wb") as handle:
                for chunk in resp.iter_bytes(chunk_size=65_536):
                    handle.write(chunk)
                    written += len(chunk)
                    if on_progress is not None:
                        on_progress(written, total)
        os.replace(tmp, target)
        return "downloaded"
    except (httpx.HTTPError, OSError) as e:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise DownloadError(f"failed to download {url}: {e}") from e
    finally:
        if owns_client:
            http.close()


def _dir_has_files(path: Path) -> bool:
    p = path.expanduser()
    return p.is_dir() and any(p.iterdir())


def target_status(cfg: Settings) -> list[tuple[str, bool, str]]:
    """Return (target_name, is_present, destination_summary) for every downloadable target."""
    resolved = cfg.with_resolved_model_paths()
    assets = file_assets_for(resolved)
    rows: list[tuple[str, bool, str]] = []
    for name in ("vad", "piper", "kokoro"):
        items = assets[name]
        present = all(a.dest.is_file() for a in items)
        rows.append((name, present, ", ".join(str(a.dest) for a in items)))
    rows.append(("wake", True, "openWakeWord built-in package cache"))
    rows.append(("whisper", _dir_has_files(resolved.stt.download_root), str(resolved.stt.download_root)))
    rows.append((
        "moonshine",
        _dir_has_files(resolved.stt.moonshine.download_root),
        str(resolved.stt.moonshine.download_root),
    ))
    rows.append((
        "supertonic",
        _dir_has_files(Path(resolved.tts.supertonic.model_dir)),
        resolved.tts.supertonic.model_dir,
    ))
    phonon_model = resolved.tts.phonon.model.strip()
    if not phonon_model or phonon_model.startswith("hf://"):
        phonon_present = True
        phonon_summary = f"{phonon_model or 'ptts default'} (Hugging Face Hub cache)"
    else:
        phonon_present = Path(phonon_model).expanduser().exists()
        phonon_summary = phonon_model
    rows.append(("phonon", phonon_present, phonon_summary))
    return rows


def download_target(
    name: TargetName,
    cfg: Settings,
    *,
    force: bool = False,
    client: httpx.Client | None = None,
    log_fn: Callable[[str], None] = print,
) -> list[str]:
    """Download or pre-cache one model target. Returns human-readable status lines."""
    resolved = cfg.with_resolved_model_paths()
    assets = file_assets_for(resolved)
    messages: list[str] = []

    if name in assets:
        for asset in assets[name]:
            def _progress(written: int, total: int | None) -> None:
                if total:
                    pct = int(written * 100 / total)
                    mb = written / 1_000_000
                    tot_mb = total / 1_000_000
                    sys.stdout.write(f"\r  {asset.name}: {mb:.1f}/{tot_mb:.1f} MB ({pct}%)")
                    sys.stdout.flush()

            use_progress = _progress if log_fn is print and sys.stdout.isatty() else None
            outcome = download_file(
                asset.url, asset.dest, force=force, client=client, on_progress=use_progress
            )
            if use_progress is not None and outcome == "downloaded":
                sys.stdout.write("\n")
            msg = f"[{outcome.upper()}] {asset.name} -> {asset.dest}"
            log_fn(msg)
            messages.append(msg)
        return messages

    if name == "wake":
        try:
            from openwakeword.utils import download_models
            download_models()
        except Exception as e:
            raise DownloadError(f"openWakeWord download failed: {e}") from e
        msg = "[DOWNLOADED] openWakeWord pretrained models"
        log_fn(msg)
        return [msg]

    if name == "whisper":
        try:
            from assistant.stt import FasterWhisperSTT
            FasterWhisperSTT(
                resolved.stt.model, resolved.stt.download_root, resolved.stt.device, resolved.stt.compute_type
            )
        except Exception as e:
            raise DownloadError(f"Whisper pre-cache failed: {e}") from e
        msg = f"[CACHED] Whisper ({resolved.stt.model}) -> {resolved.stt.download_root}"
        log_fn(msg)
        return [msg]

    if name == "moonshine":
        try:
            from assistant.stt import MoonshineSTT
            engine = MoonshineSTT(resolved.stt.moonshine.model, resolved.stt.moonshine.download_root)
            engine.close()
        except Exception as e:
            raise DownloadError(f"Moonshine pre-cache failed: {e}") from e
        msg = f"[CACHED] Moonshine ({resolved.stt.moonshine.model}) -> {resolved.stt.moonshine.download_root}"
        log_fn(msg)
        return [msg]

    if name == "supertonic":
        try:
            from assistant.tts import SupertonicTTS
            s = resolved.tts.supertonic
            SupertonicTTS(s.model_dir, s.voice, s.speed, s.steps, s.lang)
        except Exception as e:
            raise DownloadError(f"Supertonic pre-cache failed: {e}") from e
        msg = f"[CACHED] Supertonic -> {resolved.tts.supertonic.model_dir}"
        log_fn(msg)
        return [msg]

    if name == "phonon":
        try:
            from assistant.tts import PhononTTS
            p = resolved.tts.phonon
            engine = PhononTTS(p.model, p.voice, p.quant)
            # ptts downloads catalog voices lazily on first synthesis; warm once to cache it.
            engine.synthesize("ready")
        except Exception as e:
            raise DownloadError(f"Phonon pre-cache failed: {e}") from e
        label = resolved.tts.phonon.model.strip() or "default (HF Hub)"
        msg = f"[CACHED] Phonon ({label}, voice={resolved.tts.phonon.voice or 'default'})"
        log_fn(msg)
        return [msg]

    raise DownloadError(f"unknown model target: {name!r}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="pural-models",
        description="Download and pre-cache offline voice models for Pural.",
    )
    parser.add_argument(
        "targets",
        nargs="*",
        metavar="TARGET",
        help=f"models to download ({', '.join(ALL_TARGETS)}; default: {', '.join(CORE_TARGETS)})",
    )
    parser.add_argument("--all", action="store_true", help="download all supported models")
    parser.add_argument("--list", action="store_true", help="show model status and exit")
    parser.add_argument("--force", action="store_true", help="re-download files even if present")
    parser.add_argument("--config", help="path to a YAML settings file")
    args = parser.parse_args(argv)

    unknown = [t for t in args.targets if t not in ALL_TARGETS]
    if unknown:
        parser.error(f"unknown target(s): {', '.join(unknown)} (choose from {', '.join(ALL_TARGETS)})")

    try:
        cfg = load_settings(args.config)
    except ConfigError as e:
        sys.exit(f"Could not load settings: {e}")

    if args.list:
        print("Pural model cache status:")
        for name, present, summary in target_status(cfg):
            tag = "[PRESENT]" if present else "[MISSING]"
            print(f"  {tag} {name:<11} {summary}")
        return

    chosen: list[TargetName] = (
        list(ALL_TARGETS)
        if args.all
        else (args.targets or list(CORE_TARGETS))
    )
    errors = 0
    for target in chosen:
        try:
            download_target(target, cfg, force=args.force)
        except DownloadError as e:
            print(f"[ERROR] {target}: {e}", file=sys.stderr)
            errors += 1
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
