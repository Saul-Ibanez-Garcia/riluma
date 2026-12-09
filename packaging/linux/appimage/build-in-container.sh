#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_ROOT="/src"
OUTPUT_ROOT="/output"
TOOLS_ROOT="$PROJECT_ROOT/.build_assets/appimage/tools"
FFMPEG_ARCHIVE="$PROJECT_ROOT/packaging/linux/cache/ffmpeg-master-latest-linux64-gpl.tar.xz"
LINUXDEPLOY_URL="https://github.com/linuxdeploy/linuxdeploy/releases/download/1-alpha-20251107-1/linuxdeploy-x86_64.AppImage"
LINUXDEPLOY_SHA256="c20cd71e3a4e3b80c3483cef793cda3f4e990aca14014d23c544ca3ce1270b4d"
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage"
APPIMAGETOOL_SHA256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
FFMPEG_ROOT="$PROJECT_ROOT/.build_assets/linux/ffmpeg"
APPDIR="$PROJECT_ROOT/.build_assets/appimage/Riluma.AppDir"

[[ -f "$PROJECT_ROOT/build.py" ]] || { echo "ERROR: no se encuentra /src/build.py." >&2; exit 1; }
[[ -f "$FFMPEG_ARCHIVE" ]] || { echo "ERROR: falta el archivo FFmpeg verificado." >&2; exit 1; }

export HOME="$PROJECT_ROOT/.build-home"
BUILD_TMP="$PROJECT_ROOT/.build-tmp"
BUILD_CACHE="$PROJECT_ROOT/.build-cache"
mkdir -p "$HOME" "$BUILD_TMP" "$BUILD_CACHE" "$OUTPUT_ROOT" "$FFMPEG_ROOT" "$TOOLS_ROOT" "$(dirname "$APPDIR")"
if [[ ! -w "$TOOLS_ROOT" ]]; then
  echo "ERROR: el directorio de herramientas AppImage no es escribible: $TOOLS_ROOT" >&2
  echo "El contenedor debe escribir dentro del volumen /src, sin necesitar permisos de root." >&2
  exit 1
fi
export TMPDIR="$BUILD_TMP"
export TMP="$BUILD_TMP"
export TEMP="$BUILD_TMP"
export XDG_CACHE_HOME="$BUILD_CACHE"
export PIP_NO_CACHE_DIR=1
export PYTHONDONTWRITEBYTECODE=1
export PATH="$TOOLS_ROOT:$PATH"
export APPIMAGE_EXTRACT_AND_RUN=1
export QT_QPA_PLATFORM=offscreen

say() { printf '\n[Riluma AppImage] %s\n' "$*"; }

download_verified_tool() {
  local name="$1"
  local url="$2"
  local expected_sha256="$3"
  local destination="$TOOLS_ROOT/$name"
  local temporary_file="$destination.part"
  local actual_sha256

  if [[ -f "$destination" ]]; then
    actual_sha256="$(sha256sum "$destination" | awk '{print $1}')"
    if [[ "$actual_sha256" == "$expected_sha256" ]]; then
      chmod 0755 "$destination"
      return
    fi
    rm -f "$destination"
  fi

  say "Descargando herramienta de empaquetado: $name"
  curl --fail --silent --show-error --location --retry 3 \
    --output "$temporary_file" "$url"
  actual_sha256="$(sha256sum "$temporary_file" | awk '{print $1}')"
  if [[ "$actual_sha256" != "$expected_sha256" ]]; then
    rm -f "$temporary_file"
    echo "ERROR: SHA-256 incorrecto para $name. Esperado: $expected_sha256; obtenido: $actual_sha256" >&2
    exit 1
  fi
  mv "$temporary_file" "$destination"
  chmod 0755 "$destination"
}

say "Preparando herramientas AppImage verificadas…"
download_verified_tool "linuxdeploy-x86_64.AppImage" "$LINUXDEPLOY_URL" "$LINUXDEPLOY_SHA256"
download_verified_tool "appimagetool-x86_64.AppImage" "$APPIMAGETOOL_URL" "$APPIMAGETOOL_SHA256"

say "Preparando FFmpeg/FFprobe verificados…"
tar -xf "$FFMPEG_ARCHIVE" -C "$FFMPEG_ROOT"
FFMPEG_BINARY="$(find "$FFMPEG_ROOT" -type f -path '*/bin/ffmpeg' -print -quit)"
FFPROBE_BINARY="$(find "$FFMPEG_ROOT" -type f -path '*/bin/ffprobe' -print -quit)"
[[ -n "$FFMPEG_BINARY" && -x "$FFMPEG_BINARY" ]] || { echo "ERROR: ffmpeg no está en el archivo fijado." >&2; exit 1; }
[[ -n "$FFPROBE_BINARY" && -x "$FFPROBE_BINARY" ]] || { echo "ERROR: ffprobe no está en el archivo fijado." >&2; exit 1; }
"$FFMPEG_BINARY" -version | head -n 1
export PATH="$(dirname "$FFMPEG_BINARY"):$PATH"

BUILD_ARGS=(--ffmpeg-dir "$(dirname "$FFMPEG_BINARY")")
if [[ "${RILUMA_SKIP_TESTS:-0}" != "1" ]]; then
  BUILD_ARGS+=(--run-tests)
fi

say "Compilando Riluma sobre Ubuntu 22.04 (glibc base 2.35)…"
RILUMA_LINUX_PACKAGE_BUILD=1 python3 "$PROJECT_ROOT/build.py" "${BUILD_ARGS[@]}"

DIST_DIR="$PROJECT_ROOT/dist/Riluma"
[[ -x "$DIST_DIR/Riluma" ]] || { echo "ERROR: PyInstaller no generó Riluma." >&2; exit 1; }
[[ -x "$DIST_DIR/_internal/bin/ffmpeg" ]] || { echo "ERROR: FFmpeg no está incluido." >&2; exit 1; }
[[ -x "$DIST_DIR/_internal/bin/ffprobe" ]] || { echo "ERROR: FFprobe no está incluido." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/whisper-medium/model.bin" ]] || { echo "ERROR: Whisper Medium no está incluido." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/clip-vit-base-patch32/config.json" ]] || { echo "ERROR: CLIP no está incluido." >&2; exit 1; }
[[ -f "$DIST_DIR/_internal/models/yolos-tiny/config.json" ]] || { echo "ERROR: YOLOS-tiny no está incluido." >&2; exit 1; }

say "Construyendo AppDir…"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib/riluma" "$APPDIR/usr/share/licenses/io.riluma.Riluma"
cp -a "$DIST_DIR/." "$APPDIR/usr/lib/riluma/"

say "Verificando y completando las bibliotecas compartidas de PyAV…"
BUILD_PYTHON="$PROJECT_ROOT/.build_env/bin/python"
[[ -x "$BUILD_PYTHON" ]] || { echo "ERROR: no se encuentra el Python del entorno de compilación: $BUILD_PYTHON" >&2; exit 1; }
AV_LIB_SOURCE="$("$BUILD_PYTHON" -c 'from pathlib import Path; import av; print(Path(av.__file__).resolve().parent.parent / "av.libs")')"
[[ -d "$AV_LIB_SOURCE" ]] || { echo "ERROR: PyAV no contiene el directorio de bibliotecas esperado: $AV_LIB_SOURCE" >&2; exit 1; }
AV_LIB_DEST="$APPDIR/usr/lib/riluma/_internal/av.libs"
mkdir -p "$AV_LIB_DEST"
cp -a "$AV_LIB_SOURCE/." "$AV_LIB_DEST/"
SWRESAMPLE_LIBRARY="$(find "$AV_LIB_DEST" -maxdepth 1 -type f \
  \( -name 'libswresample-*.so*' -o -name 'libswresample.so*' \) -print -quit)"
[[ -n "$SWRESAMPLE_LIBRARY" ]] || {
  echo "ERROR: PyAV no incluye libswresample en $AV_LIB_SOURCE; no se puede crear un AppImage completo." >&2
  exit 1
}

install -m 0755 "$PROJECT_ROOT/packaging/linux/appimage/AppRun" "$APPDIR/AppRun"
install -m 0644 "$PROJECT_ROOT/packaging/linux/appimage/Riluma.desktop" "$APPDIR/Riluma.desktop"
install -m 0644 "$PROJECT_ROOT/src/riluma_desktop/assets/riluma_icon.png" "$APPDIR/riluma.png"
install -m 0644 "$PROJECT_ROOT/packaging/linux/FFMPEG-BUILD-NOTICE.md" "$APPDIR/usr/share/licenses/io.riluma.Riluma/FFMPEG-BUILD-NOTICE.md"
install -m 0644 "$PROJECT_ROOT/LICENSE" "$APPDIR/usr/share/licenses/io.riluma.Riluma/LICENSE"
install -m 0644 "$PROJECT_ROOT/THIRD_PARTY_NOTICES.md" "$APPDIR/usr/share/licenses/io.riluma.Riluma/THIRD_PARTY_NOTICES.md"
cp -a "$PROJECT_ROOT/LICENSES" "$APPDIR/usr/share/licenses/io.riluma.Riluma/LICENSES"

say "Verificando plugins Qt incluidos y resolviendo dependencias ELF de PyAV y PyTorch…"
BUNDLE_INTERNAL="$APPDIR/usr/lib/riluma/_internal"
AV_LIB_DIR="$BUNDLE_INTERNAL/av.libs"
TORCH_LIB_DIR="$BUNDLE_INTERNAL/torch/lib"

# PyAV instala FFmpeg dentro de av.libs; PyTorch instala libtorch.so y sus
# dependencias en torch/lib. linuxdeploy/ldd necesita ambas rutas explícitas
# porque también inspecciona ejecutables auxiliares dentro de torch/bin.
[[ -d "$AV_LIB_DIR" ]] || { echo "ERROR: faltan las bibliotecas de PyAV: $AV_LIB_DIR" >&2; exit 1; }
[[ -f "$AV_LIB_DIR/$(basename "$SWRESAMPLE_LIBRARY")" ]] || { echo "ERROR: libswresample no está disponible en el AppDir." >&2; exit 1; }
[[ -f "$TORCH_LIB_DIR/libtorch.so" ]] || {
  echo "ERROR: PyTorch no incluyó libtorch.so en $TORCH_LIB_DIR; no se puede resolver el AppImage." >&2
  exit 1
}

# PyInstaller ya incluye Qt y sus plugins de plataforma. El plugin externo
# linuxdeploy-plugin-qt exige qmake de una instalación Qt de desarrollo y no
# corresponde a este bundle autocontenido. Se validan los plugins reales y se
# deja que linuxdeploy resuelva las dependencias ELF del AppDir.
QT_PLUGIN_DIR="$BUNDLE_INTERNAL/PySide6/Qt/plugins"
[[ -f "$QT_PLUGIN_DIR/platforms/libqxcb.so" ]] || {
  echo "ERROR: falta el plugin Qt XCB incluido por PyInstaller: $QT_PLUGIN_DIR/platforms/libqxcb.so" >&2
  exit 1
}
[[ -f "$QT_PLUGIN_DIR/platforms/libqwayland.so" ]] || {
  echo "ERROR: falta el plugin Qt Wayland incluido por PyInstaller: $QT_PLUGIN_DIR/platforms/libqwayland.so" >&2
  exit 1
}

# Elimina una copia residual de una compilación anterior para impedir que un
# plugin Qt obsoleto sea descubierto desde el PATH persistente de herramientas.
rm -f "$TOOLS_ROOT/linuxdeploy-plugin-qt-x86_64.AppImage"
export LD_LIBRARY_PATH="$TORCH_LIB_DIR:$AV_LIB_DIR:$BUNDLE_INTERNAL${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$TOOLS_ROOT/linuxdeploy-x86_64.AppImage" --appdir "$APPDIR" \
  --executable "$APPDIR/usr/lib/riluma/Riluma" \
  --desktop-file "$APPDIR/Riluma.desktop" \
  --icon-file "$APPDIR/riluma.png"

say "Generando AppImage…"
ARCH=x86_64 "$TOOLS_ROOT/appimagetool-x86_64.AppImage" "$APPDIR" "$OUTPUT_ROOT/Riluma-x86_64.AppImage"
chmod 0755 "$OUTPUT_ROOT/Riluma-x86_64.AppImage"
file "$OUTPUT_ROOT/Riluma-x86_64.AppImage"
say "AppImage creado: $OUTPUT_ROOT/Riluma-x86_64.AppImage"
