#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
source "$SCRIPT_DIR/lib/common.sh"

APPIMAGE_BUILDER_IMAGE="riluma-appimage-builder:ubuntu-22.04"

show_help() {
  cat <<'HELP'
Uso:
  ./packaging/linux/build-appimage.sh [--skip-tests]

Construye únicamente Riluma-x86_64.AppImage dentro de un contenedor Ubuntu 22.04.

Requisitos del equipo de compilación:
  curl, tar, sha256sum, df, awk y Podman o Docker.

linuxdeploy y appimagetool se descargan y verifican por SHA-256 dentro del
contenedor. Qt y sus plugins de plataforma se incorporan mediante PyInstaller;
no se requiere qmake ni una instalación Qt de desarrollo en Fedora.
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
for tool in curl tar sha256sum df awk; do
  riluma_require_command "$tool"
done

CONTAINER_ENGINE="${CONTAINER_ENGINE:-}"
if [[ -z "$CONTAINER_ENGINE" ]]; then
  if command -v podman >/dev/null 2>&1; then
    CONTAINER_ENGINE="podman"
  elif command -v docker >/dev/null 2>&1; then
    CONTAINER_ENGINE="docker"
  else
    riluma_error "AppImage requiere Podman o Docker para construir sobre Ubuntu 22.04."
  fi
fi
riluma_require_command "$CONTAINER_ENGINE"

riluma_initialize_workspace "$SCRIPT_DIR"
riluma_prepare_ffmpeg
riluma_stage_sources

SOURCE_STAGE="$RILUMA_SOURCE_STAGE"
OUTPUT_DIR="$RILUMA_OUTPUT_DIR"

riluma_say "Preparando el entorno de construcción AppImage dentro de Ubuntu 22.04…"
"$CONTAINER_ENGINE" build \
  --tag "$APPIMAGE_BUILDER_IMAGE" \
  --file "$SOURCE_STAGE/packaging/linux/appimage/Dockerfile" \
  "$SOURCE_STAGE/packaging/linux/appimage"

container_arguments=(run --rm)
if [[ "$CONTAINER_ENGINE" == "podman" ]]; then
  container_arguments+=(--userns=keep-id)
  # Fedora usa SELinux por defecto; las etiquetas privadas permiten escribir
  # en los volúmenes sin desactivar el control de acceso obligatorio.
  source_volume="$SOURCE_STAGE:/src:rw,Z"
  output_volume="$OUTPUT_DIR:/output:rw,Z"
else
  container_arguments+=(--user "$(id -u):$(id -g)")
  source_volume="$SOURCE_STAGE:/src:rw"
  output_volume="$OUTPUT_DIR:/output:rw"
fi

container_arguments+=(
  --volume "$source_volume"
  --volume "$output_volume"
  --env "RILUMA_SKIP_TESTS=$RILUMA_SKIP_TESTS"
)

riluma_say "Construyendo únicamente AppImage sobre Ubuntu 22.04…"
"$CONTAINER_ENGINE" "${container_arguments[@]}" "$APPIMAGE_BUILDER_IMAGE"

APPIMAGE_PATH="$OUTPUT_DIR/Riluma-x86_64.AppImage"
[[ -s "$APPIMAGE_PATH" ]] || riluma_error "el contenedor terminó sin generar Riluma-x86_64.AppImage."
chmod 0755 "$APPIMAGE_PATH"
riluma_say "AppImage creado: $APPIMAGE_PATH"
ls -lh "$APPIMAGE_PATH"
