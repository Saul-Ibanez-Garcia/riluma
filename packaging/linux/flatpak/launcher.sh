#!/usr/bin/env sh
set -eu
APP_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export RILUMA_REQUIRE_BUNDLED_MEDIA=1
exec "$APP_ROOT/lib/riluma/Riluma" "$@"
