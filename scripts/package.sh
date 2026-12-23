#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

OS_NAME="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH_NAME="$(uname -m)"
VERSION="$(python3 -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"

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

echo "==> Verifying bundled runtime data..."
for required in \
    "${BUNDLE_DIR}/_internal/piper/espeak-ng-data/phontab" \
    "${BUNDLE_DIR}/_internal/espeakng_loader/espeak-ng-data/phontab" \
    "${BUNDLE_DIR}/_internal/ui/dist/index.html"; do
    if [ ! -f "$required" ]; then
        echo "ERROR: missing required bundled asset: $required" >&2
        exit 1
    fi
done

cp src/config.yaml "${BUNDLE_DIR}/config.example.yaml"
cp scripts/download_models.py "${BUNDLE_DIR}/download_models.py"
cp LICENSE "${BUNDLE_DIR}/LICENSE"
cp README.md "${BUNDLE_DIR}/README.md"

ARCHIVE="dist/pural-${VERSION}-${OS_NAME}-${ARCH_NAME}.tar.gz"
tar -czf "$ARCHIVE" -C dist pural

echo "==> Done!"
echo "    Bundle:  ${BUNDLE_DIR}/pural"
echo "    Archive: ${ARCHIVE}"
echo "    Models are kept separate — run 'pural-models' or 'python download_models.py' on target machine."
