#!/usr/bin/env bash
set -euo pipefail

# Build a Linux AppImage directly from an already-built Pural .deb package.
# Usage:
#   ./scripts/package_appimage.sh                           # auto-detects dist/desktop/Pural_<ver>_<arch>.deb
#   ./scripts/package_appimage.sh path/to/Pural_x.y.z.deb   # explicit .deb path
#   ./scripts/package_appimage.sh path/to/file.deb out_dir  # explicit .deb path + output directory

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ "$(uname -s)" != "Linux" ]; then
    echo "ERROR: package_appimage.sh only runs on Linux." >&2
    exit 1
fi

if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "ERROR: dpkg-deb is required to unpack the .deb package." >&2
    exit 1
fi

ARCH_NAME="$(uname -m)"
case "$ARCH_NAME" in
    x86_64)  DEB_ARCH="amd64" ;;
    aarch64) DEB_ARCH="arm64" ;;
    *)       DEB_ARCH="$ARCH_NAME" ;;
esac

# Resolve input .deb path
DEB_PATH="${1:-}"
if [ -z "$DEB_PATH" ]; then
    VERSION=""
    if command -v uv >/dev/null 2>&1; then
        VERSION="$(uv run python -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])' 2>/dev/null || true)"
    fi
    if [ -n "$VERSION" ] && [ -f "dist/desktop/Pural_${VERSION}_${DEB_ARCH}.deb" ]; then
        DEB_PATH="dist/desktop/Pural_${VERSION}_${DEB_ARCH}.deb"
    else
        DEB_PATH="$(find dist/desktop -maxdepth 1 -type f -name "Pural_*_${DEB_ARCH}.deb" 2>/dev/null | sort -V | tail -n 1 || true)"
    fi
fi

if [ -z "$DEB_PATH" ] || [ ! -f "$DEB_PATH" ]; then
    echo "ERROR: could not find a Pural .deb package." >&2
    echo "Run ./scripts/package_desktop.sh first, or pass the .deb path as an argument." >&2
    exit 1
fi

DEB_PATH="$(realpath "$DEB_PATH")"
OUT_DIR="${2:-$(dirname "$DEB_PATH")}"
mkdir -p "$OUT_DIR"
OUT_DIR="$(realpath "$OUT_DIR")"

DEB_BASE="$(basename "$DEB_PATH" .deb)"
OUT_APPIMAGE="${OUT_DIR}/${DEB_BASE}.AppImage"

# Locate AppImage packer:
# 1. Prefer system appimagetool (supports optional APPIMAGE_RUNTIME_FILE)
# 2. Fall back to Tauri's cached linuxdeploy-plugin-appimage
PACKER_KIND=""
PACKER_BIN=""
if command -v appimagetool >/dev/null 2>&1; then
    PACKER_KIND="appimagetool"
    PACKER_BIN="$(command -v appimagetool)"
else
    CACHED_PLUGIN="$(find "${HOME}/.cache/tauri" -maxdepth 2 -type f -name "linuxdeploy-plugin-appimage*.AppImage" 2>/dev/null | head -n 1 || true)"
    if [ -n "$CACHED_PLUGIN" ] && [ -x "$CACHED_PLUGIN" ]; then
        PACKER_KIND="linuxdeploy-plugin-appimage"
        PACKER_BIN="$CACHED_PLUGIN"
    else
        echo "ERROR: neither 'appimagetool' nor Tauri's cached linuxdeploy-plugin-appimage was found." >&2
        echo "Install appimagetool from https://github.com/AppImage/appimagetool/releases" >&2
        exit 1
    fi
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/pural-appimage.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT
APPDIR="${WORK_DIR}/Pural.AppDir"
mkdir -p "$APPDIR"

echo "==> Repackaging $(basename "$DEB_PATH") into AppImage (${ARCH_NAME})..."
echo "    Source: ${DEB_PATH}"
echo "    Packer: ${PACKER_KIND} (${PACKER_BIN})"

# 1. Extract the .deb payload directly into AppDir
dpkg-deb -x "$DEB_PATH" "$APPDIR"

if [ ! -x "${APPDIR}/usr/bin/pural-desktop" ]; then
    echo "ERROR: expected usr/bin/pural-desktop inside ${DEB_PATH}" >&2
    exit 1
fi

if [ ! -x "${APPDIR}/usr/lib/Pural/pural/pural" ]; then
    echo "ERROR: expected embedded backend usr/lib/Pural/pural/pural inside ${DEB_PATH}" >&2
    exit 1
fi

# 2. Prepare root desktop entry (ensure non-empty Categories for desktop-file-validate)
DESKTOP_SRC="${APPDIR}/usr/share/applications/Pural.desktop"
if [ ! -f "$DESKTOP_SRC" ]; then
    echo "ERROR: expected usr/share/applications/Pural.desktop inside ${DEB_PATH}" >&2
    exit 1
fi
sed -i 's/^Categories=[[:space:]]*$/Categories=Utility;/' "$DESKTOP_SRC"
cp "$DESKTOP_SRC" "${APPDIR}/Pural.desktop"

# 3. Prepare root icon + .DirIcon matching Icon=pural-desktop
ICON_SRC=""
for candidate in \
    "${APPDIR}/usr/share/icons/hicolor/128x128/apps/pural-desktop.png" \
    "${APPDIR}/usr/share/icons/hicolor/256x256@2/apps/pural-desktop.png" \
    "${APPDIR}/usr/share/icons/hicolor/32x32/apps/pural-desktop.png"; do
    if [ -f "$candidate" ]; then
        ICON_SRC="$candidate"
        break
    fi
done
if [ -z "$ICON_SRC" ]; then
    echo "ERROR: could not find pural-desktop.png icon inside ${DEB_PATH}" >&2
    exit 1
fi
cp "$ICON_SRC" "${APPDIR}/pural-desktop.png"
ln -sf "pural-desktop.png" "${APPDIR}/.DirIcon"

# 4. Bundle libayatana-appindicator3 as an optional fallback for distros without it
for indicator_lib in \
    "/usr/lib/${ARCH_NAME}-linux-gnu/libayatana-appindicator3.so.1" \
    "/lib/${ARCH_NAME}-linux-gnu/libayatana-appindicator3.so.1" \
    "/usr/lib64/libayatana-appindicator3.so.1" \
    "/usr/lib/libayatana-appindicator3.so.1"; do
    if [ -f "$indicator_lib" ]; then
        cp -L "$indicator_lib" "${APPDIR}/usr/lib/libayatana-appindicator3.so.1"
        break
    fi
done

# 5. Write AppRun wrapper (keeps system GTK/WebKitGTK intact and lets PyInstaller
#    use its own self-contained _internal libraries cleanly)
cat <<'EOF' > "${APPDIR}/AppRun"
#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
export APPDIR="$HERE"
export PATH="${HERE}/usr/bin:${PATH}"
export XDG_DATA_DIRS="${HERE}/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
if [ -d "${HERE}/usr/lib" ]; then
    export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+${LD_LIBRARY_PATH}:}${HERE}/usr/lib"
fi

exec "${HERE}/usr/bin/pural-desktop" "$@"
EOF
chmod +x "${APPDIR}/AppRun"

# 6. Pack AppDir into the final .AppImage
rm -f "$OUT_APPIMAGE" "${OUT_APPIMAGE}.sha256"

if [ "$PACKER_KIND" = "appimagetool" ]; then
    APPIMAGETOOL_ARGS=(--no-appstream)
    if [ -n "${APPIMAGE_RUNTIME_FILE:-}" ] && [ -f "${APPIMAGE_RUNTIME_FILE}" ]; then
        APPIMAGETOOL_ARGS+=(--runtime-file "${APPIMAGE_RUNTIME_FILE}")
    fi
    ARCH="$ARCH_NAME" APPIMAGE_EXTRACT_AND_RUN=1 "$PACKER_BIN" "${APPIMAGETOOL_ARGS[@]}" "$APPDIR" "$OUT_APPIMAGE"
else
    (
        cd "$OUT_DIR"
        ARCH="$ARCH_NAME" APPIMAGE_EXTRACT_AND_RUN=1 LDAI_NO_APPSTREAM=1 LDAI_OUTPUT="$OUT_APPIMAGE" "$PACKER_BIN" --appdir "$APPDIR"
    )
fi

chmod +x "$OUT_APPIMAGE"

# 7. Generate SHA-256 checksum
if command -v sha256sum >/dev/null 2>&1; then
    (cd "$OUT_DIR" && sha256sum "$(basename "$OUT_APPIMAGE")" > "$(basename "$OUT_APPIMAGE").sha256")
elif command -v shasum >/dev/null 2>&1; then
    (cd "$OUT_DIR" && shasum -a 256 "$(basename "$OUT_APPIMAGE")" > "$(basename "$OUT_APPIMAGE").sha256")
fi

echo "==> Done! Built AppImage from .deb:"
ls -lh "$OUT_APPIMAGE" "${OUT_APPIMAGE}.sha256"
