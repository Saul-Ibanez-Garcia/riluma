"""Persistencia atómica y acotada para cachés técnicas y semánticas.

Cada dominio usa un archivo/nombre distinto. Un fallo de caché nunca debe
convertirse en un fallo del procesamiento multimedia.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any


class JsonCacheStore:
    """Almacén JSON local, limitado por tamaño y con reemplazo atómico."""

    def __init__(self, path: str | Path, max_bytes: int) -> None:
        self.path = Path(path).expanduser()
        self.max_bytes = max(1, int(max_bytes))
        self._lock = threading.RLock()

    def load(self) -> Any | None:
        with self._lock:
            try:
                if not self.path.is_file() or self.path.stat().st_size > self.max_bytes:
                    return None
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
                return None

    def save(self, payload: Any) -> bool:
        temporary_path: Path | None = None
        try:
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) > self.max_bytes:
                return False
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                descriptor, temporary_name = tempfile.mkstemp(
                    prefix=f".{self.path.name}.", suffix=".tmp", dir=str(self.path.parent),
                )
                temporary_path = Path(temporary_name)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary_path, self.path)
                temporary_path = None
                self._sync_directory()
            return True
        except (OSError, TypeError, ValueError):
            return False
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def clear(self) -> bool:
        with self._lock:
            try:
                self.path.unlink(missing_ok=True)
                return True
            except OSError:
                return False

    def _sync_directory(self) -> None:
        try:
            descriptor = os.open(str(self.path.parent), os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError:
            pass


def cache_root() -> Path:
    override = os.environ.get("RILUMA_CACHE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Riluma" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "Riluma"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "riluma-legacy"


def technical_cache_store() -> JsonCacheStore:
    """Caché técnica (FFprobe, perfiles de vídeo); separada de resultados CLIP."""
    return JsonCacheStore(cache_root() / "video_profiles_v1.json", max_bytes=2 * 1024 * 1024)


def semantic_cache_store() -> JsonCacheStore:
    """Caché semántica CLIP; no comparte claves ni archivo con la técnica."""
    return JsonCacheStore(cache_root() / "semantic-cache-v1.json", max_bytes=12 * 1024 * 1024)


def frame_quality_cache_store() -> JsonCacheStore:
    """Puntuaciones de fotogramas por archivo y marca temporal, con límite propio."""
    return JsonCacheStore(cache_root() / "frame-quality-v1.json", max_bytes=1024 * 1024)


__all__ = [
    "JsonCacheStore", "cache_root", "technical_cache_store",
    "semantic_cache_store", "frame_quality_cache_store",
]
