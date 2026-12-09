#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Operaciones de recuperación y limpieza de archivos temporales."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Any

try:
    from .riluma_backend.infrastructure.json_project_repository import (
        JsonProjectRepository, ProjectStorageError, atomic_write_text,
    )
except ImportError:
    from riluma_backend.infrastructure.json_project_repository import (
        JsonProjectRepository, ProjectStorageError, atomic_write_text,
    )


@dataclass(frozen=True, slots=True)
class RecoveryAssessment:
    """Resultado explicable de la inspección de un punto de recuperación."""

    available: bool
    reason: str
    autosave_path: Path
    autosave_mtime_ns: int = 0
    clean_marker_mtime_ns: int = 0


class ProjectRecoveryService:
    """Gestiona la migración del autosave legado y su detección segura."""

    @staticmethod
    def migrate_legacy_state(target_dir: str | Path, logger: logging.Logger | None = None) -> None:
        target = Path(target_dir).expanduser()
        home = Path.home()
        data_home = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")).expanduser()
        candidates = [data_home / "Riluma"]
        if sys.platform == "win32":
            local_app_data = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
            candidates[:0] = [local_app_data / "Riluma"]
        elif sys.platform == "darwin":
            support = home / "Library" / "Application Support" / "Riluma"
            candidates[:0] = [support]

        wanted = ("session_autosave.json", "clean_exit.marker")
        for legacy_dir in candidates:
            try:
                if legacy_dir.resolve(strict=False) == target.resolve(strict=False):
                    continue
                if not any((legacy_dir / name).is_file() for name in wanted):
                    continue
                copied_any = False
                target.mkdir(parents=True, exist_ok=True)
                for name in wanted:
                    source = legacy_dir / name
                    destination = target / name
                    if source.is_file() and not destination.exists():
                        shutil.copy2(source, destination)
                        copied_any = True
                if copied_any:
                    if logger:
                        logger.info("Se migró una copia del estado recuperable de una carpeta anterior de Riluma.")
                    return
            except OSError:
                continue

    @staticmethod
    def inspect_recovery(
        autosave_path: str | Path, clean_marker_path: str | Path,
    ) -> RecoveryAssessment:
        """Inspecciona un autosave y explica por qué puede o no recuperarse."""
        autosave = Path(autosave_path).expanduser()
        clean_marker = Path(clean_marker_path).expanduser()
        try:
            if not autosave.is_file():
                return RecoveryAssessment(False, "No existe un punto de recuperación.", autosave)
            autosave_stat = autosave.stat()
            clean_stat = clean_marker.stat() if clean_marker.is_file() else None
            clean_time = clean_stat.st_mtime_ns if clean_stat else 0
            if autosave_stat.st_mtime_ns <= clean_time:
                return RecoveryAssessment(
                    False, "El último cierre fue limpio; no hay cambios pendientes de recuperar.",
                    autosave, autosave_stat.st_mtime_ns, clean_time,
                )
            data = json.loads(autosave.read_text(encoding="utf-8"))
            try:
                JsonProjectRepository.validate_payload(data)
            except ProjectStorageError as exc:
                reason = str(exc).replace("lista de videos", "lista de clips")
                return RecoveryAssessment(
                    False, f"El punto de recuperación está dañado: {reason}", autosave,
                    autosave_stat.st_mtime_ns, clean_time,
                )
            return RecoveryAssessment(
                True, "Hay cambios posteriores al último cierre limpio.", autosave,
                autosave_stat.st_mtime_ns, clean_time,
            )
        except (OSError, UnicodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
            return RecoveryAssessment(False, f"No se pudo validar el punto de recuperación: {exc}", autosave)

    @staticmethod
    def write_autosave(autosave_path: str | Path, payload: Mapping[str, Any]) -> Path:
        """Escribe un checkpoint validado sin exponer un JSON parcial ante un cierre abrupto."""
        checkpoint = dict(payload)
        checkpoint["autosave"] = True
        return JsonProjectRepository().save(Path(autosave_path).expanduser(), checkpoint)

    @staticmethod
    def mark_clean_exit(clean_marker_path: str | Path) -> Path:
        """Publica el marcador de cierre limpio después de completar el guardado final."""
        return atomic_write_text(clean_marker_path, f"clean-exit {time.time_ns()}\n")

    @staticmethod
    def restore_autosave(autosave_path: str | Path, destination_path: str | Path) -> Path:
        """Restaura un autosave validado como documento normal, mediante escritura atómica."""
        repository = JsonProjectRepository()
        payload = dict(repository.load(Path(autosave_path).expanduser()))
        payload.pop("autosave", None)
        payload.pop("project_dir", None)
        return repository.save(Path(destination_path).expanduser(), payload)

    @staticmethod
    def cleanup_stale_temporary_files(
        directory: str | Path, older_than_seconds: float = 86400.0,
        now_ns: int | None = None,
    ) -> tuple[Path, ...]:
        """Retira temporales abandonados por un cierre abrupto, nunca archivos recientes."""
        root = Path(directory).expanduser()
        if not root.is_dir():
            return ()
        threshold = max(0.0, float(older_than_seconds)) * 1_000_000_000
        current_time = time.time_ns() if now_ns is None else int(now_ns)
        removed: list[Path] = []
        for candidate in root.glob(".*.tmp"):
            try:
                if not candidate.is_file() or candidate.is_symlink():
                    continue
                if current_time - candidate.stat().st_mtime_ns < threshold:
                    continue
                candidate.unlink()
                removed.append(candidate)
            except OSError:
                continue
        return tuple(removed)

    @staticmethod
    def is_available(autosave_path: str | Path, clean_marker_path: str | Path) -> bool:
        """Fachada compatible; la explicación detallada está en inspect_recovery()."""
        return ProjectRecoveryService.inspect_recovery(autosave_path, clean_marker_path).available

    @staticmethod
    def create_draft_output(directory: str | Path, prefix: str, suffix: str) -> Path:
        """Reserva una ruta temporal libre para un render que aún no existe."""
        target_dir = Path(directory).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)
        descriptor, raw_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=str(target_dir))
        os.close(descriptor)
        target = Path(raw_path)
        target.unlink(missing_ok=True)
        return target

    @staticmethod
    def discard_output(path: str | Path, tracked_paths: Iterable[str]) -> list[str]:
        """Elimina un borrador fallido y lo retira del registro de temporales."""
        target = Path(path)
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        target_key = os.path.normcase(str(target.resolve(strict=False)))
        return [
            str(item) for item in tracked_paths
            if os.path.normcase(str(Path(item).resolve(strict=False))) != target_key
        ]

    @staticmethod
    def prune_outputs(paths: Iterable[str], keep_path: str = "") -> list[str]:
        """Elimina previews obsoletas y devuelve rutas que no pudieron borrarse."""
        keep_key = os.path.normcase(str(Path(keep_path).resolve(strict=False))) if keep_path else ""
        remaining: list[str] = []
        for raw_path in paths:
            draft_path = Path(raw_path)
            draft_key = os.path.normcase(str(draft_path.resolve(strict=False)))
            if keep_key and draft_key == keep_key:
                remaining.append(str(draft_path))
                continue
            try:
                draft_path.unlink(missing_ok=True)
            except OSError:
                remaining.append(str(draft_path))
        return remaining


__all__ = ["ProjectRecoveryService"]
