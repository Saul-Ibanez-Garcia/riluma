#!/usr/bin/env bash

# Funciones compartidas por los dos empaquetadores Linux independientes.
# Este archivo no es un punto de entrada: se carga desde build-flatpak.sh o
# build-appimage.sh.

riluma_say() {
  printf '\n[Riluma Linux] %s\n' "$*"
}

riluma_error() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

riluma_require_command() {
  local command_name="$1"
  command -v "$command_name" >/dev/null 2>&1 || {
    printf "ERROR: falta la herramienta de compilación '%s'.\n" "$command_name" >&2
    exit 2
  }
}

riluma_validate_architecture() {
  local architecture
  architecture="$(uname -m)"
  if [[ "$architecture" != "x86_64" ]]; then
    riluma_error "esta entrega prepara distribuciones x86_64; arquitectura detectada: $architecture."
  fi
}

riluma_initialize_workspace() {
  local script_dir="$1"
  RILUMA_PROJECT_ROOT="$(cd -- "$script_dir/../.." && pwd -P)"

  if [[ ! -f "$RILUMA_PROJECT_ROOT/build.py" || ! -d "$RILUMA_PROJECT_ROOT/src" ]]; then
    printf 'ERROR: no se pudo identificar la raíz del proyecto Riluma: %s\n' "$RILUMA_PROJECT_ROOT" >&2
    printf 'Ejecuta el script desde una copia completa del proyecto.\n' >&2
    exit 2
  fi

  RILUMA_APP_ID="io.riluma.Riluma"
  RILUMA_FLATPAK_RUNTIME="26.08"
  RILUMA_FFMPEG_RELEASE_TAG="autobuild-2026-12-02-15-56"
  RILUMA_FFMPEG_ASSET_NAME="ffmpeg-N-129461-ga2c031c450-linux64-gpl.tar.xz"
  RILUMA_FFMPEG_ARCHIVE_NAME="ffmpeg-master-latest-linux64-gpl.tar.xz"
  RILUMA_FFMPEG_CHECKSUMS_NAME="checksums.sha256"
  RILUMA_FFMPEG_RELEASE_BASE_URL="https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/$RILUMA_FFMPEG_RELEASE_TAG"
  RILUMA_FFMPEG_URL="$RILUMA_FFMPEG_RELEASE_BASE_URL/$RILUMA_FFMPEG_ASSET_NAME"
  RILUMA_FFMPEG_CHECKSUMS_URL="$RILUMA_FFMPEG_RELEASE_BASE_URL/$RILUMA_FFMPEG_CHECKSUMS_NAME"

  RILUMA_VERSION="$(tr -d '\r\n' < "$RILUMA_PROJECT_ROOT/src/VERSION")"
  if [[ ! "$RILUMA_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    riluma_error "versión de Riluma no válida en src/VERSION: $RILUMA_VERSION"
  fi
  RILUMA_OUTPUT_DIR="${RILUMA_OUTPUT_DIR:-$RILUMA_PROJECT_ROOT/../Riluma_${RILUMA_VERSION}_Linux_Distributions}"
  mkdir -p "$RILUMA_OUTPUT_DIR"
  RILUMA_OUTPUT_DIR="$(cd "$RILUMA_OUTPUT_DIR" && pwd -P)"

  # Fedora puede montar /tmp como tmpfs. Los modelos y las dependencias Qt
  # necesitan un volumen persistente con espacio suficiente.
  local default_work_parent
  default_work_parent="${XDG_CACHE_HOME:-$HOME/.cache}"
  RILUMA_WORK_ROOT="${RILUMA_BUILD_WORKDIR:-$default_work_parent/riluma-linux-build-${UID}}"
  mkdir -p "$RILUMA_WORK_ROOT"
  RILUMA_WORK_ROOT="$(cd "$RILUMA_WORK_ROOT" && pwd -P)"
  mkdir -p "$RILUMA_WORK_ROOT/tmp"
  export TMPDIR="$RILUMA_WORK_ROOT/tmp"
  export TMP="$TMPDIR"
  export TEMP="$TMPDIR"

  local minimum_free_gib available_kib available_gib
  minimum_free_gib="${RILUMA_MIN_FREE_GIB:-8}"
  if [[ ! "$minimum_free_gib" =~ ^[0-9]+$ ]]; then
    riluma_error "RILUMA_MIN_FREE_GIB debe ser un entero no negativo."
  fi

  available_kib="$(df -Pk -- "$RILUMA_WORK_ROOT" | awk 'END {print $4}')"
  available_gib=$((available_kib / 1024 / 1024))
  printf '\n[Riluma Linux] Espacio libre en el volumen de trabajo: %s GiB (%s).\n' \
    "$available_gib" "$RILUMA_WORK_ROOT"
  if (( available_gib < minimum_free_gib )); then
    printf 'ERROR: espacio insuficiente (mínimo recomendado: %s GiB).\n' "$minimum_free_gib" >&2
    printf 'Puedes elegir otro volumen con RILUMA_BUILD_WORKDIR=/ruta/con/espacio.\n' >&2
    printf 'Para ajustar conscientemente el umbral: RILUMA_MIN_FREE_GIB=6.\n' >&2
    exit 1
  fi

  RILUMA_SOURCE_STAGE="$RILUMA_WORK_ROOT/source"
  RILUMA_FFMPEG_CACHE="$RILUMA_PROJECT_ROOT/packaging/linux/cache"
  RILUMA_FFMPEG_ARCHIVE="$RILUMA_FFMPEG_CACHE/$RILUMA_FFMPEG_ARCHIVE_NAME"

  # Recupera una caché creada por las primeras revisiones del empaquetador.
  local legacy_ffmpeg_archive
  legacy_ffmpeg_archive="$RILUMA_PROJECT_ROOT/../packaging/linux/cache/$RILUMA_FFMPEG_ARCHIVE_NAME"
  if [[ ! -f "$RILUMA_FFMPEG_ARCHIVE" && -f "$legacy_ffmpeg_archive" ]]; then
    mkdir -p "$RILUMA_FFMPEG_CACHE"
    cp -p "$legacy_ffmpeg_archive" "$RILUMA_FFMPEG_ARCHIVE"
  fi
}

riluma_prepare_ffmpeg() {
  mkdir -p "$RILUMA_FFMPEG_CACHE"

  local checksums_file expected_hash actual_hash
  checksums_file="$RILUMA_FFMPEG_CACHE/$RILUMA_FFMPEG_CHECKSUMS_NAME"

  riluma_say "Obteniendo el manifiesto SHA-256 del release fijado $RILUMA_FFMPEG_RELEASE_TAG…"
  if ! curl --fail --location --retry 3 --retry-delay 1 \
    --output "$checksums_file.part" "$RILUMA_FFMPEG_CHECKSUMS_URL"; then
    rm -f "$checksums_file.part"
    riluma_error "no se pudo descargar el manifiesto SHA-256 de FFmpeg."
  fi
  mv "$checksums_file.part" "$checksums_file"

  expected_hash="$(awk -v asset="$RILUMA_FFMPEG_ASSET_NAME" '
    {
      filename = $2
      sub(/^\*/, "", filename)
      if (filename == asset) {
        print $1
        exit
      }
    }
  ' "$checksums_file")"

  if [[ ! "$expected_hash" =~ ^[[:xdigit:]]{64}$ ]]; then
    riluma_error "el manifiesto oficial no contiene un SHA-256 válido para $RILUMA_FFMPEG_ASSET_NAME."
  fi

  if [[ -f "$RILUMA_FFMPEG_ARCHIVE" ]]; then
    actual_hash="$(sha256sum "$RILUMA_FFMPEG_ARCHIVE" | awk '{print $1}')"
    if [[ "$actual_hash" != "$expected_hash" ]]; then
      riluma_say "La copia cacheada de FFmpeg no corresponde al release fijado; se reemplazará."
      rm -f "$RILUMA_FFMPEG_ARCHIVE"
    fi
  fi

  if [[ ! -f "$RILUMA_FFMPEG_ARCHIVE" ]]; then
    riluma_say "Descargando FFmpeg/FFprobe estáticos desde el asset versionado…"
    rm -f "$RILUMA_FFMPEG_ARCHIVE.part"
    if ! curl --fail --location --retry 3 --retry-delay 1 \
      --output "$RILUMA_FFMPEG_ARCHIVE.part" "$RILUMA_FFMPEG_URL"; then
      rm -f "$RILUMA_FFMPEG_ARCHIVE.part"
      riluma_error "no se pudo descargar el archivo FFmpeg fijado."
    fi
    mv "$RILUMA_FFMPEG_ARCHIVE.part" "$RILUMA_FFMPEG_ARCHIVE"
  fi

  actual_hash="$(sha256sum "$RILUMA_FFMPEG_ARCHIVE" | awk '{print $1}')"
  if [[ "$actual_hash" != "$expected_hash" ]]; then
    rm -f "$RILUMA_FFMPEG_ARCHIVE" "$RILUMA_FFMPEG_ARCHIVE.part"
    printf 'ERROR: SHA-256 de FFmpeg no coincide con el manifiesto oficial.\n' >&2
    printf '  Esperado: %s\n  Obtenido: %s\n  Asset: %s\n' \
      "$expected_hash" "$actual_hash" "$RILUMA_FFMPEG_ASSET_NAME" >&2
    exit 1
  fi

  riluma_say "FFmpeg verificado contra el manifiesto del release: $actual_hash"
}

riluma_stage_sources() {
  riluma_say "Creando copia limpia de fuentes fuera del árbol del proyecto…"
  rm -rf "$RILUMA_SOURCE_STAGE"
  mkdir -p "$RILUMA_SOURCE_STAGE"

  tar --warning=no-timestamp -C "$RILUMA_PROJECT_ROOT" \
    --exclude='./.git' \
    --exclude='./.build_env' \
    --exclude='./.build_assets' \
    --exclude='./build' \
    --exclude='./dist' \
    --exclude='./.pytest_cache' \
    --exclude='*/__pycache__' \
    --exclude='*.pyc' \
    -cf - . | tar --warning=no-timestamp -C "$RILUMA_SOURCE_STAGE" -xf -

  if [[ ! -f "$RILUMA_SOURCE_STAGE/build.py" ]]; then
    riluma_error "la copia temporal no contiene build.py: $RILUMA_SOURCE_STAGE"
  fi
}

riluma_parse_skip_tests() {
  RILUMA_SKIP_TESTS="0"
  while (($#)); do
    case "$1" in
      --skip-tests) RILUMA_SKIP_TESTS="1" ;;
      -h|--help) return 10 ;;
      *) printf 'ERROR: argumento no reconocido: %s\n' "$1" >&2; return 2 ;;
    esac
    shift
  done
  return 0
}

riluma_print_common_help() {
  cat <<'HELP'
Opciones comunes:
  --skip-tests   Omite pytest dentro del entorno de construcción.
  -h, --help     Muestra esta ayuda.

Variables de entorno:
  RILUMA_OUTPUT_DIR       Directorio para el paquete final.
  RILUMA_BUILD_WORKDIR    Volumen persistente para temporales y fuentes.
  RILUMA_MIN_FREE_GIB     Espacio libre mínimo (8 GiB por defecto).
HELP
}
