# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building a portable Pural bundle (models downloaded separately)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
UI_DIST = ROOT / "ui" / "dist"

datas = [
    (str(ROOT / "src" / "config.yaml"), "."),
]
if UI_DIST.is_dir():
    datas.append((str(UI_DIST), "ui/dist"))

binaries = []
hiddenimports = [
    *collect_submodules("assistant"),
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

for pkg in (
    "onnxruntime",
    "sounddevice",
    "piper",
    "openwakeword",
    "faster_whisper",
    "moonshine_voice",
    "kokoro_onnx",
    "supertonic",
    "ptts",
):
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
        datas.extend(pkg_datas)
        binaries.extend(pkg_bins)
        hiddenimports.extend(pkg_hidden)
    except Exception:
        pass  # optional engine not installed in this build environment

a = Analysis(
    [str(ROOT / "src" / "assistant" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pural",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="pural",
)
