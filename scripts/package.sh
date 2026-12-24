#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

OS_NAME="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH_NAME="$(uname -m)"
VERSION="$(uv run python -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"

echo "==> Building Pural v${VERSION} (${OS_NAME}-${ARCH_NAME})"

if [ -d "ui" ]; then
    echo "==> Building Svelte 5 UI bundle with Bun..."
    bun install --cwd ui --frozen-lockfile || bun install --cwd ui
    bun run --cwd ui check
    bun run --cwd ui build
fi

echo "==> Running unit test suite..."
uv run pytest -q

echo "==> Building portable PyInstaller bundle..."
uv run --group packaging pyinstaller --noconfirm --clean packaging/pural.spec

BUNDLE_DIR="dist/pural"
PIPER_PHONTAB="${BUNDLE_DIR}/_internal/piper/espeak-ng-data/phontab"
ESPEAK_PHONTAB="${BUNDLE_DIR}/_internal/espeakng_loader/espeak-ng-data/phontab"
UI_INDEX="${BUNDLE_DIR}/_internal/ui/dist/index.html"
INTENT_CNN="${BUNDLE_DIR}/_internal/assistant/data/intent_cnn.npz"

echo "==> Verifying bundled runtime data..."
if [ ! -f "$ESPEAK_PHONTAB" ]; then
    echo "ERROR: missing required bundled asset: $ESPEAK_PHONTAB" >&2
    exit 1
fi
if [ ! -f "$PIPER_PHONTAB" ]; then
    echo "    Note: $PIPER_PHONTAB not bundled separately; Piper will use espeakng_loader/espeak-ng-data fallback."
fi
if [ ! -f "$UI_INDEX" ]; then
    echo "ERROR: missing required bundled asset: $UI_INDEX" >&2
    exit 1
fi
if [ ! -f "$INTENT_CNN" ]; then
    echo "ERROR: missing required bundled asset: $INTENT_CNN" >&2
    exit 1
fi

cp src/config.yaml "${BUNDLE_DIR}/config.example.yaml"
cp scripts/download_models.py "${BUNDLE_DIR}/download_models.py"
cp LICENSE "${BUNDLE_DIR}/LICENSE"
cp README.md "${BUNDLE_DIR}/README.md"

ARCHIVE="dist/pural-${VERSION}-${OS_NAME}-${ARCH_NAME}.tar.gz"
CHECKSUM="${ARCHIVE}.sha256"
tar -czf "$ARCHIVE" -C dist pural

if command -v sha256sum >/dev/null 2>&1; then
    (cd dist && sha256sum "$(basename "$ARCHIVE")" > "$(basename "$CHECKSUM")")
elif command -v shasum >/dev/null 2>&1; then
    (cd dist && shasum -a 256 "$(basename "$ARCHIVE")" > "$(basename "$CHECKSUM")")
fi

echo "==> Done!"
echo "    Bundle:   ${BUNDLE_DIR}/pural"
echo "    Archive:  ${ARCHIVE}"
if [ -f "$CHECKSUM" ]; then
    echo "    Checksum: ${CHECKSUM}"
fi
echo "    Models are kept separate — run './pural --download-models' on target machine."
