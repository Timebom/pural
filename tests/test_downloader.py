import sys

import httpx
import pytest

from assistant.config import (
    KokoroSettings,
    Settings,
    TTSSettings,
    VADSettings,
)
from assistant.controller import _warm_backend
from assistant.downloader import (
    DownloadError,
    download_file,
    download_target,
    file_assets_for,
    target_status,
)
from assistant.server import _default_static_dir


def _client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_download_file_writes_atomically_skips_existing_and_forces(tmp_path):
    dest = tmp_path / "nested" / "model.onnx"
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=f"payload-{calls}".encode(), headers={"content-length": "9"})

    client = _client_for(handler)
    progress: list[tuple[int, int | None]] = []
    assert download_file("https://example.test/m.onnx", dest, client=client,
                         on_progress=lambda w, t: progress.append((w, t))) == "downloaded"
    assert dest.read_bytes() == b"payload-1"
    assert not dest.with_name("model.onnx.part").exists()
    assert progress == [(9, 9)]

    # Existing file is skipped unless force=True
    assert download_file("https://example.test/m.onnx", dest, client=client) == "skipped"
    assert calls == 1

    assert download_file("https://example.test/m.onnx", dest, force=True, client=client) == "downloaded"
    assert dest.read_bytes() == b"payload-2"
    assert calls == 2


def test_download_file_cleans_up_part_file_on_http_error(tmp_path):
    dest = tmp_path / "bad.onnx"
    client = _client_for(lambda req: httpx.Response(404))
    with pytest.raises(DownloadError, match="404"):
        download_file("https://example.test/missing", dest, client=client)
    assert not dest.exists()
    assert not dest.with_name("bad.onnx.part").exists()


def test_download_target_and_target_status(tmp_path):
    cfg = Settings(
        vad=VADSettings(path=tmp_path / "vad" / "silero.onnx"),
        tts=TTSSettings(
            path=tmp_path / "tts" / "alba.onnx",
            kokoro=KokoroSettings(
                model=tmp_path / "kokoro" / "k.onnx",
                voices=tmp_path / "kokoro" / "v.bin",
            ),
        ),
    )
    before = dict((name, present) for name, present, _ in target_status(cfg))
    assert before["vad"] is False and before["piper"] is False and before["kokoro"] is False

    seen_urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        return httpx.Response(200, content=b"ok")

    client = _client_for(handler)
    logs: list[str] = []
    download_target("vad", cfg, client=client, log_fn=logs.append)
    download_target("piper", cfg, client=client, log_fn=logs.append)
    download_target("kokoro", cfg, client=client, log_fn=logs.append)

    assert len(seen_urls) == 5  # 1 vad + 2 piper (.onnx + .onnx.json) + 2 kokoro
    after = dict((name, present) for name, present, _ in target_status(cfg))
    assert after["vad"] is True and after["piper"] is True and after["kokoro"] is True
    assert len(file_assets_for(cfg)["piper"]) == 2


def test_default_static_dir_prefers_pyinstaller_meipass(monkeypatch, tmp_path):
    bundle_ui = tmp_path / "ui" / "dist"
    bundle_ui.mkdir(parents=True)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert _default_static_dir() == bundle_ui


def test_warm_backend_calls_chat_and_swallows_errors():
    called: list[int] = []

    class Good:
        def chat(self, messages):
            called.append(len(messages))

    class Broken:
        def chat(self, messages):
            raise RuntimeError("offline")

    _warm_backend(Good())
    assert called == [1]
    _warm_backend(Broken())  # must never raise


def test_downloader_cli_list_and_unknown_target(tmp_path, capsys):
    from assistant.downloader import main

    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text("", encoding="utf-8")
    main(["--list", "--config", str(cfg_file)])
    out = capsys.readouterr().out
    assert "Pural model cache status:" in out and "vad" in out and "moonshine" in out

    with pytest.raises(SystemExit):
        main(["bogus"])


def test_main_cli_download_models_forwards_args(monkeypatch, tmp_path):
    from assistant import __main__ as cli

    seen: list[list[str]] = []
    monkeypatch.setattr("assistant.downloader.main", lambda argv: seen.append(list(argv)))

    cfg_path = str(tmp_path / "cfg.yaml")
    for cli_args, expected in [
        (["assistant", "--download-models"], []),
        (["assistant", "--download-models", "vad", "whisper"], ["vad", "whisper"]),
        (["assistant", "--download-models", "all", "--force"], ["--force", "--all"]),
        (["assistant", "--download-models", "list", "--config", cfg_path], ["--config", cfg_path, "--list"]),
    ]:
        seen.clear()
        monkeypatch.setattr(sys, "argv", cli_args)
        cli.main()
        assert seen == [expected]

    # Mutually exclusive with --ui
    monkeypatch.setattr(sys, "argv", ["assistant", "--ui", "--download-models"])
    with pytest.raises(SystemExit):
        cli.main()


def test_download_target_phonon_warms_voice(monkeypatch):
    from types import SimpleNamespace
    import numpy as np

    calls: list = []

    class FakeTTS:
        sample_rate = 24000

        def __init__(self, *args, **kwargs):
            calls.append(("init", args, kwargs))

        def synth(self, text, voice=None):
            calls.append(("synth", text, voice))
            return np.zeros(4, dtype=np.float32)

    monkeypatch.setitem(sys.modules, "ptts", SimpleNamespace(TTS=FakeTTS))
    logs: list[str] = []
    download_target("phonon", Settings(), log_fn=logs.append)
    assert calls == [
        ("init", (), {"lang": "en", "quant": "q8"}),
        ("synth", "ready", "Zoey"),
    ]
    assert any("Phonon" in line for line in logs)


def test_download_target_emits_byte_level_progress_and_sizes(tmp_path):
    from assistant.downloader import ALL_TARGETS, TARGET_SIZE_MB, DownloadProgress

    assert set(TARGET_SIZE_MB) == set(ALL_TARGETS)

    payload_a = b"A" * 100_000
    payload_b = b"B" * 50_000

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".onnx"):
            return httpx.Response(200, content=payload_a, headers={"content-length": str(len(payload_a))})
        return httpx.Response(200, content=payload_b, headers={"content-length": str(len(payload_b))})

    cfg = Settings(models_dir=tmp_path / "models")
    events: list[DownloadProgress] = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        msgs = download_target(
            "kokoro",
            cfg,
            client=client,
            log_fn=lambda _m: None,
            progress_cb=events.append,
        )

    assert len(msgs) == 2
    assert any(e.phase == "downloading" and e.percent is not None for e in events)
    assert events[-1].phase == "done"
    assert events[-1].percent == 100.0
    assert events[-1].target == "kokoro"
