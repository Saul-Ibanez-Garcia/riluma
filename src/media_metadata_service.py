#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Caché asíncrona de metadatos de video para la línea de tiempo."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

try:
    from .media_runtime import probe_media
except ImportError:
    from media_runtime import probe_media


DurationCallback = Callable[[str, int, int, float, str], None]


class MediaMetadataService:
    """Consulta duraciones con concurrencia limitada y caché por huella del archivo."""

    def __init__(self, max_workers: int = 3) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="RilumaMediaProbe"
        )
        self._cache: dict[str, float] = {}
        self._signatures: dict[str, tuple[int, int]] = {}
        self._pending: dict[str, tuple[int, int]] = {}
        self._errors: dict[str, str] = {}

    @staticmethod
    def _key(path: str | Path) -> str:
        return str(Path(path).expanduser().resolve(strict=False))

    @staticmethod
    def _signature(path: str | Path) -> tuple[int, int]:
        stat = Path(path).stat()
        return int(stat.st_size), int(stat.st_mtime_ns)

    @staticmethod
    def _probe(path: str) -> tuple[float, str]:
        try:
            duration, stream_types = probe_media(path, "video")
            if "video" not in stream_types or duration <= 0:
                return 0.0, "El archivo no contiene una pista de video utilizable."
            return float(duration), ""
        except Exception as exc:
            return 0.0, str(exc)

    def request(self, path: str | Path, on_ready: DurationCallback) -> None:
        key = self._key(path)
        try:
            signature = self._signature(key)
        except OSError as exc:
            self._errors[key] = str(exc)
            return
        if self._cache.get(key) is not None and self._signatures.get(key) == signature:
            return
        if self._pending.get(key) == signature:
            return
        self._pending[key] = signature
        try:
            future = self._executor.submit(self._probe, key)
        except RuntimeError as exc:
            self._pending.pop(key, None)
            self._errors[key] = str(exc)
            return

        def completed(done) -> None:
            try:
                duration, error = done.result()
            except Exception as exc:
                duration, error = 0.0, str(exc)
            on_ready(key, signature[0], signature[1], float(duration), str(error))

        future.add_done_callback(completed)

    def accept_result(
        self,
        path: str,
        file_size: int,
        mtime_ns: int,
        duration: float,
        error: str,
        on_ready: DurationCallback,
    ) -> tuple[bool, bool]:
        """Devuelve (resultado_aceptado, archivo_cambio_durante_la_consulta)."""
        key = self._key(path)
        signature = (int(file_size), int(mtime_ns))
        if self._pending.get(key) != signature:
            return False, False
        self._pending.pop(key, None)
        try:
            current_signature = self._signature(key)
        except OSError:
            current_signature = None
        if current_signature != signature:
            self._cache.pop(key, None)
            self._signatures.pop(key, None)
            self._errors.pop(key, None)
            if current_signature is not None:
                self.request(key, on_ready)
            return False, True
        self._cache[key] = max(0.0, float(duration))
        self._signatures[key] = signature
        if error:
            self._errors[key] = str(error)
        else:
            self._errors.pop(key, None)
        return True, False

    def duration(self, path: str, on_ready: DurationCallback) -> float:
        if not path:
            return 0.0
        candidate = Path(path).expanduser()
        if not candidate.is_file():
            return 0.0
        key = self._key(candidate)
        try:
            signature = self._signature(candidate)
        except OSError:
            return 0.0
        cached = self._cache.get(key)
        if cached is not None and self._signatures.get(key) == signature:
            return float(cached)
        if cached is not None:
            self._cache.pop(key, None)
            self._signatures.pop(key, None)
            self._errors.pop(key, None)
        self.request(key, on_ready)
        return 0.0

    def status(self, path: str, on_ready: DurationCallback) -> str:
        if not path:
            return ""
        key = self._key(path)
        duration = self.duration(key, on_ready)
        if duration > 0:
            return f"{duration:.1f} s"
        if key in self._pending:
            return "Analizando duración…"
        if not Path(key).is_file():
            return "Archivo no encontrado"
        error = self._errors.get(key, "")
        return "Duración no disponible" + (f": {error[:120]}" if error else "")

    def trim_range(
        self,
        path: str,
        trims: dict[str, dict[str, float]],
        on_ready: DurationCallback,
    ) -> tuple[float, float]:
        duration = self.duration(path, on_ready)
        trim = trims.get(self._key(path), {})
        try:
            start = max(0.0, min(duration, float(trim.get("start", 0.0))))
            end = max(0.0, min(duration, float(trim.get("end", duration))))
        except (TypeError, ValueError):
            start, end = 0.0, duration
        if end - start < 0.15:
            start, end = 0.0, duration
        return start, end

    def invalidate(self, *paths: str) -> None:
        for raw_path in paths:
            if not raw_path:
                continue
            key = self._key(raw_path)
            self._cache.pop(key, None)
            self._signatures.pop(key, None)
            self._pending.pop(key, None)
            self._errors.pop(key, None)

    def clear(self) -> None:
        self._cache.clear()
        self._signatures.clear()
        self._pending.clear()
        self._errors.clear()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


__all__ = ["MediaMetadataService"]
