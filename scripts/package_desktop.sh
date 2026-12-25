#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(uv run python -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"
OS_NAME="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH_NAME="$(uname -m)"

echo "==> Building all-in-one Pural Desktop v${VERSION} (${OS_NAME}-${ARCH_NAME})"

# 1. Build & verify portable Python backend (dist/pural) + Svelte UI + unit test suite
./scripts/package.sh

if [ ! -f "dist/pural/pural" ]; then
    echo "ERROR: expected PyInstaller backend at dist/pural/pural" >&2
    exit 1
fi

# 2. Build native Tauri v2 desktop installers with dist/pural embedded as a resource
# On Linux, target deb and rpm only (skip AppImage, whose linuxdeploy ELF scanner
# conflicts with self-contained PyInstaller *.libs shared libraries).
BUNDLE_ROOT="ui/src-tauri/target/release/bundle"
rm -rf "$BUNDLE_ROOT"

TAURI_ARGS=(--config src-tauri/tauri.bundle.json)
if [ "$OS_NAME" = "linux" ]; then
    TAURI_ARGS+=(--bundles deb,rpm)
fi

echo "==> Building native Tauri v2 desktop bundle (embedding dist/pural)..."
bun run --cwd ui tauri build "${TAURI_ARGS[@]}"

# 3. Collect installers into dist/desktop/ with SHA-256 checksums
OUT_DIR="dist/desktop"
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"

FOUND=0
while IFS= read -r -d '' artifact; do
    base="$(basename "$artifact")"
    cp "$artifact" "${OUT_DIR}/${base}"
    if command -v sha256sum >/dev/null 2>&1; then
        (cd "$OUT_DIR" && sha256sum "$base" > "${base}.sha256")
    elif command -v shasum >/dev/null 2>&1; then
        (cd "$OUT_DIR" && shasum -a 256 "$base" > "${base}.sha256")
    fi
    FOUND=$((FOUND + 1))
done < <(find "$BUNDLE_ROOT" -type f \( -name "*.deb" -o -name "*.rpm" -o -name "*.dmg" \) -print0)

if [ "$FOUND" -eq 0 ]; then
    echo "WARNING: no installer files found under ${BUNDLE_ROOT}" >&2
else
    echo "==> Done! Collected ${FOUND} desktop installer(s) in ${OUT_DIR}/:"
    ls -lh "$OUT_DIR"
fi
