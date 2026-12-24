# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building a portable Pural bundle (models downloaded separately)."""

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

ROOT = Path(SPECPATH).parent
UI_DIST = ROOT / "ui" / "dist"
ASSISTANT_DATA = ROOT / "src" / "assistant" / "data"

datas = [
    (str(ROOT / "src" / "config.yaml"), "."),
]
if UI_DIST.is_dir():
    datas.append((str(UI_DIST), "ui/dist"))
if ASSISTANT_DATA.is_dir():
    datas.append((str(ASSISTANT_DATA), "assistant/data"))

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


def _pkg_dir(pkg_name: str) -> Path | None:
    spec = importlib.util.find_spec(pkg_name)
    if spec is None:
        return None
    if spec.submodule_search_locations:
        return Path(next(iter(spec.submodule_search_locations)))
    if spec.origin:
        return Path(spec.origin).parent
    return None


def _bundle_espeak_package(pkg_name: str) -> None:
    """Explicitly bundle espeak-ng-data (including phontab) and shared libs."""
    root = _pkg_dir(pkg_name)
    if root is None:
        print(f"[pural.spec] warning: {pkg_name} not installed; skipping espeak data")
        return
    espeak_dir = root / "espeak-ng-data"
    if espeak_dir.is_dir():
        datas.append((str(espeak_dir), f"{pkg_name}/espeak-ng-data"))
    else:
        print(f"[pural.spec] warning: {espeak_dir} not found")
    for pattern in (
        "libespeak-ng*.so*",
        "libespeak-ng*.dylib",
        "espeak-ng*.dll",
        "espeakbridge*.so",
        "espeakbridge*.pyd",
        "espeakbridge*.dylib",
    ):
        for lib in root.glob(pattern):
            if lib.is_file():
                binaries.append((str(lib), pkg_name))


# Piper needs special handling so optional piper.train (torch/lightning) never aborts collection.
if _pkg_dir("piper") is not None:
    datas.extend(collect_data_files("piper"))
    binaries.extend(collect_dynamic_libs("piper"))
    hiddenimports.extend(
        collect_submodules(
            "piper",
            filter=lambda name: not name.startswith("piper.train") and name != "piper.http_server",
        )
    )
    _bundle_espeak_package("piper")

# Kokoro depends on espeakng_loader + phonemizer for phonemization data and libespeak-ng.
_bundle_espeak_package("espeakng_loader")

for pkg in (
    "onnxruntime",
    "sounddevice",
    "openwakeword",
    "faster_whisper",
    "moonshine_voice",
    "kokoro_onnx",
    "espeakng_loader",
    "phonemizer",
    "supertonic",
    "ptts",
    "pycaw",
    "comtypes",
    "tzdata",
):
    if _pkg_dir(pkg) is None:
        continue
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
        datas.extend(pkg_datas)
        binaries.extend(pkg_bins)
        hiddenimports.extend(pkg_hidden)
    except Exception as e:
        print(f"[pural.spec] warning: collect_all({pkg!r}) failed: {e}")

a = Analysis(
    [str(ROOT / "src" / "assistant" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter", "piper.train"],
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
