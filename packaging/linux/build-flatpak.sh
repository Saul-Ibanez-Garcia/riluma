#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
source "$SCRIPT_DIR/lib/common.sh"

show_help() {
  cat <<'HELP'
Uso:
  ./packaging/linux/build-flatpak.sh [--skip-tests]

Construye únicamente io.riluma.Riluma.flatpak para x86_64.

Requisitos del equipo de compilación:
  curl, tar, sha256sum, df, awk, stat, flatpak y flatpak-builder.

El script prepara FFmpeg/FFprobe, verifica su SHA-256, instala el runtime y
SDK Flatpak 26.08 para el usuario actual y genera el bundle .flatpak.
HELP
  riluma_print_common_help
}

if riluma_parse_skip_tests "$@"; then
  :
else
  parse_status=$?
  if (( parse_status == 10 )); then
    show_help
    exit 0
  fi
  exit "$parse_status"
fi

riluma_validate_architecture
for tool in curl tar sha256sum df awk stat flatpak flatpak-builder; do
  riluma_require_command "$tool"
done

riluma_initialize_workspace "$SCRIPT_DIR"
riluma_prepare_ffmpeg
riluma_stage_sources

FLATPAK_BUILD_DIR="$RILUMA_WORK_ROOT/flatpak-build"
FLATPAK_STATE_DIR="$RILUMA_WORK_ROOT/flatpak-state"
FLATPAK_REPO="$RILUMA_WORK_ROOT/flatpak-repo"
MANIFEST="$RILUMA_SOURCE_STAGE/packaging/linux/flatpak/$RILUMA_APP_ID.yml"
BUNDLE_PATH="$RILUMA_OUTPUT_DIR/$RILUMA_APP_ID.flatpak"

[[ -f "$MANIFEST" ]] || riluma_error "no se encuentra el manifiesto Flatpak: $MANIFEST"

riluma_say "Preparando runtime y SDK Flatpak $RILUMA_FLATPAK_RUNTIME para el usuario actual…"
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user --assumeyes flathub \
  "org.freedesktop.Platform//$RILUMA_FLATPAK_RUNTIME" \
  "org.freedesktop.Sdk//$RILUMA_FLATPAK_RUNTIME"

riluma_say "Construyendo payload Flatpak…"
rm -rf "$FLATPAK_BUILD_DIR" "$FLATPAK_REPO"
mkdir -p "$FLATPAK_BUILD_DIR" "$FLATPAK_STATE_DIR"

# flatpak-builder exige state-dir y target-dir en el mismo sistema de archivos.
state_device="$(stat -c '%d' "$FLATPAK_STATE_DIR")"
target_device="$(stat -c '%d' "$FLATPAK_BUILD_DIR")"
if [[ "$state_device" != "$target_device" ]]; then
  printf 'ERROR: el estado y el destino Flatpak no están en el mismo sistema de archivos.\n' >&2
  printf '  Estado:  %s\n  Destino: %s\n' "$FLATPAK_STATE_DIR" "$FLATPAK_BUILD_DIR" >&2
  exit 1
fi

if [[ "$RILUMA_SKIP_TESTS" == "1" ]]; then
  export RILUMA_SKIP_TESTS=1
else
  unset RILUMA_SKIP_TESTS || true
fi

flatpak-builder --force-clean --user --install-deps-from=flathub \
  --state-dir="$FLATPAK_STATE_DIR" \
  --repo="$FLATPAK_REPO" "$FLATPAK_BUILD_DIR" "$MANIFEST"

APP_EXECUTABLE="$FLATPAK_BUILD_DIR/files/lib/riluma/Riluma"
FFMPEG_BINARY="$FLATPAK_BUILD_DIR/files/lib/riluma/_internal/bin/ffmpeg"
FFPROBE_BINARY="$FLATPAK_BUILD_DIR/files/lib/riluma/_internal/bin/ffprobe"
[[ -x "$APP_EXECUTABLE" ]] || riluma_error "falta Riluma en el payload Flatpak."
[[ -x "$FFMPEG_BINARY" ]] || riluma_error "FFmpeg no quedó incorporado al payload Flatpak."
[[ -x "$FFPROBE_BINARY" ]] || riluma_error "FFprobe no quedó incorporado al payload Flatpak."
[[ -f "$FLATPAK_BUILD_DIR/files/lib/riluma/_internal/models/whisper-medium/model.bin" ]] || \
  riluma_error "Whisper Medium no quedó incorporado al payload Flatpak."
[[ -f "$FLATPAK_BUILD_DIR/files/lib/riluma/_internal/models/clip-vit-base-patch32/config.json" ]] || \
  riluma_error "CLIP no quedó incorporado al payload Flatpak."
[[ -f "$FLATPAK_BUILD_DIR/files/lib/riluma/_internal/models/yolos-tiny/config.json" ]] || \
  riluma_error "YOLOS-tiny no quedó incorporado al payload Flatpak."

riluma_say "Generando bundle Flatpak…"
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
  "$FLATPAK_REPO" "$BUNDLE_PATH" "$RILUMA_APP_ID" stable

[[ -s "$BUNDLE_PATH" ]] || riluma_error "Flatpak Builder terminó sin generar un bundle válido."
riluma_say "Flatpak creado: $BUNDLE_PATH"
ls -lh "$BUNDLE_PATH"
