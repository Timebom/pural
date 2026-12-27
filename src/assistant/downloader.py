import argparse
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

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

TARGET_SIZE_MB: dict[TargetName, float] = {
    "vad": 2.3,
    "piper": 61.0,
    "kokoro": 338.0,
    "wake": 14.0,
    "whisper": 142.0,
    "moonshine": 137.0,
    "supertonic": 383.0,
    "phonon": 65.0,
}


@dataclass(frozen=True)
class DownloadAsset:
    name: str
    url: str
    dest: Path


@dataclass(frozen=True)
class DownloadProgress:
    target: str
    phase: Literal["downloading", "verifying", "done", "error"]
    asset: str
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    percent: float | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "phase": self.phase,
            "asset": self.asset,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "percent": round(self.percent, 1) if self.percent is not None else None,
            "detail": self.detail,
        }


ProgressCallback = Callable[[DownloadProgress], None]


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / 1_000_000:.1f} MB"


def _dir_size_bytes(path: Path) -> int:
    root = path.expanduser()
    if not root.is_dir():
        return 0
    total = 0
    try:
        for entry in root.rglob("*"):
            try:
                if entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


@contextmanager
def _poll_dir_progress(
    target: TargetName,
    asset_label: str,
    watch_dir: Path,
    progress_cb: ProgressCallback | None,
) -> Iterator[None]:
    """Poll a local cache directory during library-managed downloads so the UI shows live progress."""
    if progress_cb is None:
        yield
        return

    expected_bytes = int(TARGET_SIZE_MB.get(target, 100.0) * 1_000_000)
    base_bytes = _dir_size_bytes(watch_dir)
    progress_cb(
        DownloadProgress(
            target=target,
            phase="downloading",
            asset=asset_label,
            downloaded_bytes=0,
            total_bytes=expected_bytes,
            percent=0.0 if base_bytes == 0 else None,
            detail=f"Preparing {asset_label} (~{TARGET_SIZE_MB.get(target, 0):.0f} MB)...",
        )
    )

    stop = threading.Event()

    def _poller() -> None:
        last_bytes = -1
        while not stop.wait(0.25):
            cur = _dir_size_bytes(watch_dir)
            effective = cur if base_bytes == 0 else max(0, cur - base_bytes)
            if effective == last_bytes:
                continue
            last_bytes = effective
            pct = min(95.0, (effective / expected_bytes) * 100.0) if expected_bytes > 0 and effective > 0 else None
            detail = (
                f"{_format_mb(effective)} / ~{_format_mb(expected_bytes)}"
                if effective > 0
                else f"Downloading {asset_label}..."
            )
            progress_cb(
                DownloadProgress(
                    target=target,
                    phase="downloading",
                    asset=asset_label,
                    downloaded_bytes=effective,
                    total_bytes=expected_bytes,
                    percent=pct,
                    detail=detail,
                )
            )

    thread = threading.Thread(target=_poller, name=f"dl-poll-{target}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1.0)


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
    progress_cb: ProgressCallback | None = None,
) -> list[str]:
    """Download or pre-cache one model target. Returns human-readable status lines."""
    resolved = cfg.with_resolved_model_paths()
    assets = file_assets_for(resolved)
    messages: list[str] = []

    if name in assets:
        asset_list = assets[name]
        num_assets = len(asset_list)
        for idx, asset in enumerate(asset_list):
            if progress_cb is not None:
                progress_cb(
                    DownloadProgress(
                        target=name,
                        phase="downloading",
                        asset=asset.name,
                        downloaded_bytes=0,
                        total_bytes=None,
                        percent=(idx / num_assets) * 100.0,
                        detail=f"Checking {asset.name}...",
                    )
                )

            last_emit = 0.0

            def _progress(written: int, total: int | None) -> None:
                nonlocal last_emit
                if log_fn is print and sys.stdout.isatty() and total:
                    pct_int = int(written * 100 / total)
                    mb = written / 1_000_000
                    tot_mb = total / 1_000_000
                    sys.stdout.write(f"\r  {asset.name}: {mb:.1f}/{tot_mb:.1f} MB ({pct_int}%)")
                    sys.stdout.flush()
                if progress_cb is not None:
                    now = time.monotonic()
                    done_chunk = total is not None and written >= total
                    if not done_chunk and (now - last_emit) < 0.10:
                        return
                    last_emit = now
                    asset_frac = (written / total) if total and total > 0 else None
                    overall_pct = (
                        ((idx + asset_frac) / num_assets) * 100.0
                        if asset_frac is not None
                        else None
                    )
                    detail = (
                        f"{_format_mb(written)} / {_format_mb(total)}"
                        if total
                        else f"{_format_mb(written)} downloaded"
                    )
                    progress_cb(
                        DownloadProgress(
                            target=name,
                            phase="downloading",
                            asset=asset.name,
                            downloaded_bytes=written,
                            total_bytes=total,
                            percent=overall_pct,
                            detail=detail,
                        )
                    )

            use_progress = (
                _progress
                if (progress_cb is not None or (log_fn is print and sys.stdout.isatty()))
                else None
            )
            outcome = download_file(
                asset.url, asset.dest, force=force, client=client, on_progress=use_progress
            )
            if log_fn is print and sys.stdout.isatty() and outcome == "downloaded":
                sys.stdout.write("\n")
            if progress_cb is not None:
                size_now = asset.dest.stat().st_size if asset.dest.is_file() else 0
                progress_cb(
                    DownloadProgress(
                        target=name,
                        phase="done" if idx + 1 == num_assets else "downloading",
                        asset=asset.name,
                        downloaded_bytes=size_now,
                        total_bytes=size_now or None,
                        percent=((idx + 1) / num_assets) * 100.0,
                        detail="Already cached" if outcome == "skipped" else f"Downloaded {_format_mb(size_now)}",
                    )
                )
            msg = f"[{outcome.upper()}] {asset.name} -> {asset.dest}"
            log_fn(msg)
            messages.append(msg)
        return messages

    if name == "wake":
        if progress_cb is not None:
            progress_cb(
                DownloadProgress(
                    target="wake",
                    phase="downloading",
                    asset="openWakeWord pretrained models",
                    percent=None,
                    detail="Downloading wake-word models (~14 MB)...",
                )
            )
        try:
            from openwakeword.utils import download_models
            download_models()
        except Exception as e:
            raise DownloadError(f"openWakeWord download failed: {e}") from e
        if progress_cb is not None:
            progress_cb(
                DownloadProgress(
                    target="wake",
                    phase="done",
                    asset="openWakeWord pretrained models",
                    percent=100.0,
                    detail="Wake-word models ready",
                )
            )
        msg = "[DOWNLOADED] openWakeWord pretrained models"
        log_fn(msg)
        return [msg]

    if name == "whisper":
        label = f"Whisper ({resolved.stt.model})"
        try:
            from assistant.stt import FasterWhisperSTT
            with _poll_dir_progress("whisper", label, resolved.stt.download_root, progress_cb):
                FasterWhisperSTT(
                    resolved.stt.model, resolved.stt.download_root, resolved.stt.device, resolved.stt.compute_type
                )
        except Exception as e:
            raise DownloadError(f"Whisper pre-cache failed: {e}") from e
        if progress_cb is not None:
            final_bytes = _dir_size_bytes(resolved.stt.download_root)
            progress_cb(
                DownloadProgress(
                    target="whisper",
                    phase="done",
                    asset=label,
                    downloaded_bytes=final_bytes,
                    total_bytes=final_bytes or None,
                    percent=100.0,
                    detail=f"Cached ({_format_mb(final_bytes)})" if final_bytes else "Cached",
                )
            )
        msg = f"[CACHED] Whisper ({resolved.stt.model}) -> {resolved.stt.download_root}"
        log_fn(msg)
        return [msg]

    if name == "moonshine":
        label = f"Moonshine ({resolved.stt.moonshine.model})"
        try:
            from assistant.stt import MoonshineSTT
            with _poll_dir_progress("moonshine", label, resolved.stt.moonshine.download_root, progress_cb):
                engine = MoonshineSTT(resolved.stt.moonshine.model, resolved.stt.moonshine.download_root)
                engine.close()
        except Exception as e:
            raise DownloadError(f"Moonshine pre-cache failed: {e}") from e
        if progress_cb is not None:
            final_bytes = _dir_size_bytes(resolved.stt.moonshine.download_root)
            progress_cb(
                DownloadProgress(
                    target="moonshine",
                    phase="done",
                    asset=label,
                    downloaded_bytes=final_bytes,
                    total_bytes=final_bytes or None,
                    percent=100.0,
                    detail=f"Cached ({_format_mb(final_bytes)})" if final_bytes else "Cached",
                )
            )
        msg = f"[CACHED] Moonshine ({resolved.stt.moonshine.model}) -> {resolved.stt.moonshine.download_root}"
        log_fn(msg)
        return [msg]

    if name == "supertonic":
        st_dir = Path(resolved.tts.supertonic.model_dir)
        try:
            from assistant.tts import SupertonicTTS
            s = resolved.tts.supertonic
            with _poll_dir_progress("supertonic", "Supertonic TTS", st_dir, progress_cb):
                SupertonicTTS(s.model_dir, s.voice, s.speed, s.steps, s.lang)
        except Exception as e:
            raise DownloadError(f"Supertonic pre-cache failed: {e}") from e
        if progress_cb is not None:
            final_bytes = _dir_size_bytes(st_dir)
            progress_cb(
                DownloadProgress(
                    target="supertonic",
                    phase="done",
                    asset="Supertonic TTS",
                    downloaded_bytes=final_bytes,
                    total_bytes=final_bytes or None,
                    percent=100.0,
                    detail=f"Cached ({_format_mb(final_bytes)})" if final_bytes else "Cached",
                )
            )
        msg = f"[CACHED] Supertonic -> {resolved.tts.supertonic.model_dir}"
        log_fn(msg)
        return [msg]

    if name == "phonon":
        if progress_cb is not None:
            progress_cb(
                DownloadProgress(
                    target="phonon",
                    phase="downloading",
                    asset="Phonon 31M (HF Hub)",
                    percent=None,
                    detail="Downloading & warming Phonon 31M (~65 MB)...",
                )
            )
        try:
            from assistant.tts import PhononTTS
            p = resolved.tts.phonon
            engine = PhononTTS(p.model, p.voice, p.quant)
            # ptts downloads catalog voices lazily on first synthesis; warm once to cache it.
            engine.synthesize("ready")
        except Exception as e:
            raise DownloadError(f"Phonon pre-cache failed: {e}") from e
        if progress_cb is not None:
            progress_cb(
                DownloadProgress(
                    target="phonon",
                    phase="done",
                    asset="Phonon 31M (HF Hub)",
                    percent=100.0,
                    detail="Cached & ready",
                )
            )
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
