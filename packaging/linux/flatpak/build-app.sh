#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../../.." && pwd -P)"
FFMPEG_ARCHIVE="$PROJECT_ROOT/packaging/linux/cache/ffmpeg-master-latest-linux64-gpl.tar.xz"
FFMPEG_ROOT="$PROJECT_ROOT/.build_assets/linux/ffmpeg"

[[ -f "$PROJECT_ROOT/build.py" ]] || { echo "ERROR: build.py no está en el directorio de fuentes." >&2; exit 1; }
[[ -f "$FFMPEG_ARCHIVE" ]] || { echo "ERROR: falta el archivo FFmpeg fijado: $FFMPEG_ARCHIVE" >&2; exit 1; }

# Mantener temporales y cachés de pip dentro del volumen de construcción del
# Flatpak. /tmp del sandbox puede ser pequeño y agotar espacio al instalar Qt.
BUILD_TMP="$PROJECT_ROOT/.build-tmp"
BUILD_CACHE="$PROJECT_ROOT/.build-cache"
mkdir -p "$BUILD_TMP" "$BUILD_CACHE"
export TMPDIR="$BUILD_TMP"
export TMP="$BUILD_TMP"
export TEMP="$BUILD_TMP"
export XDG_CACHE_HOME="$BUILD_CACHE"
export PIP_NO_CACHE_DIR=1
export PYTHONDONTWRITEBYTECODE=1

mkdir -p "$FFMPEG_ROOT"
tar -xf "$FFMPEG_ARCHIVE" -C "$FFMPEG_ROOT"
FFMPEG_BINARY="$(find "$FFMPEG_ROOT" -type f -path '*/bin/ffmpeg' -print -quit)"
FFPROBE_BINARY="$(find "$FFMPEG_ROOT" -type f -path '*/bin/ffprobe' -print -quit)"
[[ -n "$FFMPEG_BINARY" && -x "$FFMPEG_BINARY" ]] || { echo "ERROR: el archivo FFmpeg no contiene un ejecutable bin/ffmpeg." >&2; exit 1; }
[[ -n "$FFPROBE_BINARY" && -x "$FFPROBE_BINARY" ]] || { echo "ERROR: el archivo FFmpeg no contiene un ejecutable bin/ffprobe." >&2; exit 1; }

"$FFMPEG_BINARY" -version | head -n 1
"$FFPROBE_BINARY" -version | head -n 1
export PATH="$(dirname "$FFMPEG_BINARY"):$PATH"
export QT_QPA_PLATFORM=offscreen

BUILD_ARGS=(--ffmpeg-dir "$(dirname "$FFMPEG_BINARY")")
if [[ "${RILUMA_SKIP_TESTS:-0}" != "1" ]]; then
  BUILD_ARGS+=(--run-tests)
fi

RILUMA_LINUX_PACKAGE_BUILD=1 python3 "$PROJECT_ROOT/build.py" "${BUILD_ARGS[@]}"

DIST_DIR="$PROJECT_ROOT/dist/Riluma"
[[ -x "$DIST_DIR/Riluma" ]] || { echo "ERROR: PyInstaller no generó dist/Riluma/Riluma." >&2; exit 1; }
[[ -x "$DIST_DIR/_internal/bin/ffmpeg" ]] || { echo "ERROR: PyInstaller no copió FFmpeg en _internal/bin." >&2; exit 1; }
[[ -x "$DIST_DIR/_internal/bin/ffprobe" ]] || { echo "ERROR: PyInstaller no copió FFprobe en _internal/bin." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/whisper-medium/model.bin" ]] || { echo "ERROR: PyInstaller no incorporó Whisper Medium." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/clip-vit-base-patch32/config.json" ]] || { echo "ERROR: PyInstaller no incorporó CLIP." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/yolos-tiny/config.json" ]] || { echo "ERROR: PyInstaller no incorporó YOLOS-tiny." >&2; exit 1; }

install -d /app/bin /app/lib/riluma /app/share/applications /app/share/icons/hicolor/512x512/apps /app/share/metainfo /app/share/licenses/io.riluma.Riluma
cp -a "$DIST_DIR/." /app/lib/riluma/
install -m 0755 "$PROJECT_ROOT/packaging/linux/flatpak/launcher.sh" /app/bin/riluma
install -m 0644 "$PROJECT_ROOT/packaging/linux/flatpak/io.riluma.Riluma.desktop" /app/share/applications/io.riluma.Riluma.desktop
install -m 0644 "$PROJECT_ROOT/packaging/linux/flatpak/io.riluma.Riluma.metainfo.xml" /app/share/metainfo/io.riluma.Riluma.metainfo.xml
install -m 0644 "$PROJECT_ROOT/src/riluma_desktop/assets/riluma_icon.png" /app/share/icons/hicolor/512x512/apps/io.riluma.Riluma.png
install -m 0644 "$PROJECT_ROOT/LICENSE" /app/share/licenses/io.riluma.Riluma/LICENSE
install -m 0644 "$PROJECT_ROOT/THIRD_PARTY_NOTICES.md" /app/share/licenses/io.riluma.Riluma/THIRD_PARTY_NOTICES.md
cp -a "$PROJECT_ROOT/LICENSES" /app/share/licenses/io.riluma.Riluma/LICENSES
install -m 0644 "$PROJECT_ROOT/packaging/linux/FFMPEG-BUILD-NOTICE.md" /app/share/licenses/io.riluma.Riluma/FFMPEG-BUILD-NOTICE.md

printf 'Riluma Flatpak payload installed into /app.\n'
