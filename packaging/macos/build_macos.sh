#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"
APP_NAME="Riluma"

show_help() {
  cat <<'HELP'
Construye la aplicación de escritorio Riluma para la arquitectura nativa del Mac.

Uso:
  bash packaging/macos/build_macos.sh [opciones de build.py]

Opciones habituales:
  --no-ai       Omite PyTorch, Transformers, CLIP y YOLOS (obligatorio en Intel).
  --run-tests   Ejecuta las pruebas antes de empaquetar.
  --keep-build  Conserva los directorios temporales de PyInstaller.
  -h, --help    Muestra esta ayuda.

El resultado es dist/Riluma.app y un ZIP nativo para arm64 o x86_64.
HELP
}

for argument in "$@"; do
  if [[ "$argument" == "-h" || "$argument" == "--help" ]]; then
    show_help
    exit 0
  fi
done

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

say() {
  printf '\n[Riluma macOS] %s\n' "$*"
}

if [[ "$(uname -s)" != "Darwin" ]]; then
  fail "este script debe ejecutarse en macOS; no genera bundles Mac desde Linux o Windows."
fi

macos_version="$(sw_vers -productVersion)"
macos_major="${macos_version%%.*}"
if (( macos_major < 14 )); then
  fail "se requiere macOS 14 o posterior; versión detectada: $macos_version."
fi

command -v xcode-select >/dev/null 2>&1 || fail "instala Xcode Command Line Tools."
xcode-select -p >/dev/null 2>&1 || fail "ejecuta 'xcode-select --install' para instalar las herramientas de Apple."
command -v brew >/dev/null 2>&1 || fail "instala Homebrew desde https://brew.sh/."
command -v python3 >/dev/null 2>&1 || fail "instala Python 3.10 o posterior; se recomienda Python 3.12."
command -v ffmpeg >/dev/null 2>&1 || fail "falta FFmpeg. Instálalo con: brew install ffmpeg"
command -v ffprobe >/dev/null 2>&1 || fail "falta FFprobe. Reinstala FFmpeg con: brew install ffmpeg"

architecture="$(uname -m)"
python_version="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
python_architecture="$(python3 -c 'import platform; print(platform.machine())')"
[[ "$python_architecture" == "$architecture" ]] || fail "Python es $python_architecture pero el Mac es $architecture. Instala Python de la misma arquitectura (evita mezclar Rosetta y Apple Silicon)."
python3 - "$python_version" <<'PY'
import sys
major, minor = map(int, sys.argv[1].split("."))
if (major, minor) < (3, 10):
    raise SystemExit("ERROR: Riluma requiere Python 3.10 o posterior.")
PY

case "$architecture" in
  arm64)
    say "Se generará un bundle nativo Apple Silicon. La IA se incluirá por defecto."
    ;;
  x86_64)
    has_no_ai=0
    for argument in "$@"; do
      [[ "$argument" == "--no-ai" ]] && has_no_ai=1
    done
    if (( has_no_ai == 0 )); then
      fail "en Intel Mac usa --no-ai: el stack PyTorch actual de Riluma está preparado para Apple Silicon."
    fi
    say "Se generará un bundle nativo Intel sin el stack opcional PyTorch/CLIP/YOLOS."
    ;;
  *)
    fail "arquitectura no soportada por esta receta: $architecture."
    ;;
esac

SOURCE_ICON="$PROJECT_ROOT/src/riluma_desktop/assets/riluma_icon.png"
[[ -s "$SOURCE_ICON" ]] || fail "no se encuentra el icono PNG: $SOURCE_ICON"
command -v sips >/dev/null 2>&1 || fail "no se encuentra sips, incluido en macOS."
command -v iconutil >/dev/null 2>&1 || fail "no se encuentra iconutil, incluido en macOS."

VERSION="$(tr -d '\r\n' < "$PROJECT_ROOT/src/VERSION")"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "versión inválida en src/VERSION: $VERSION"
BUILD_ROOT="$PROJECT_ROOT/build/macos"
ICONSET="$BUILD_ROOT/Riluma.iconset"
ICON_FILE="$BUILD_ROOT/Riluma.icns"
DIST_ROOT="$PROJECT_ROOT/dist"
mkdir -p "$BUILD_ROOT" "$DIST_ROOT"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"

create_icon() {
  local size="$1"
  local filename="$2"
  sips -s format png -z "$size" "$size" "$SOURCE_ICON" --out "$ICONSET/$filename" >/dev/null
}

create_icon 16 icon_16x16.png
create_icon 32 icon_16x16@2x.png
create_icon 32 icon_32x32.png
create_icon 64 icon_32x32@2x.png
create_icon 128 icon_128x128.png
create_icon 256 icon_128x128@2x.png
create_icon 256 icon_256x256.png
create_icon 512 icon_256x256@2x.png
create_icon 512 icon_512x512.png
create_icon 1024 icon_512x512@2x.png
iconutil -c icns "$ICONSET" -o "$ICON_FILE"

say "Compilando Riluma ${VERSION} para ${architecture}…"
cd "$PROJECT_ROOT"
python3 build.py --icon "$ICON_FILE" "$@"

APP_PATH="$DIST_ROOT/$APP_NAME.app"
[[ -d "$APP_PATH/Contents" ]] || fail "PyInstaller no generó el bundle esperado: $APP_PATH"
[[ -x "$APP_PATH/Contents/MacOS/$APP_NAME" ]] || fail "el ejecutable principal no existe o no es ejecutable."
/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP_PATH/Contents/Info.plist" >/dev/null

ARCHIVE_PATH="$DIST_ROOT/Riluma-${VERSION}-macos-${architecture}.zip"
rm -f "$ARCHIVE_PATH"
ditto -c -k --sequesterRsrc --keepParent "$APP_PATH" "$ARCHIVE_PATH"
[[ -s "$ARCHIVE_PATH" ]] || fail "no se generó el ZIP de la aplicación."

say "Bundle creado: $APP_PATH"
say "Archivo de distribución: $ARCHIVE_PATH"
say "Arquitectura: $architecture"
say "FFmpeg/FFprobe se resuelven desde Homebrew en tiempo de ejecución; no se copian al bundle."
say "La aplicación no está firmada ni notarizada. Consulta docs/PACKAGING_MACOS.md antes de distribuirla fuera de tu equipo."
