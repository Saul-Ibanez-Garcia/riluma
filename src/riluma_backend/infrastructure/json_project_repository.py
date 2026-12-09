"""Repositorio JSON con migraciones versionadas y persistencia atómica."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from uuid import UUID
from weakref import WeakValueDictionary
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from ..application.ports import ProjectRepositoryPort
from .project_migrations import (
    CURRENT_SCHEMA_VERSION, PROJECT_FORMAT, ProjectMigrationError,
    migrate_project_payload, utc_timestamp,
)

PROJECT_SCHEMA_VERSION = CURRENT_SCHEMA_VERSION


class ProjectStorageError(ValueError):
    """Error de lectura, validación o persistencia de un documento de proyecto."""


@dataclass(frozen=True, slots=True)
class ProjectMigrationResult:
    path: Path
    previous_version: int
    current_version: int
    changed: bool
    backup_path: Path | None = None


_PATH_LOCKS: WeakValueDictionary[str, threading.RLock] = WeakValueDictionary()
_PATH_LOCKS_GUARD = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    key = os.path.normcase(str(path.resolve(strict=False)))
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.RLock())


def atomic_write_json(destination: str | Path, payload: Mapping[str, Any]) -> Path:
    """Escribe un objeto JSON con fsync y reemplazo atómico, sin validar esquema."""
    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent,
            prefix=f".{target.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary_name = stream.name
            json.dump(dict(payload), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
        temporary_name = None
        _sync_directory(target.parent)
        return target
    except (OSError, TypeError, ValueError) as exc:
        raise ProjectStorageError(f"No se pudo escribir el documento {target}: {exc}") from exc
    finally:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass


def atomic_write_text(destination: str | Path, content: str) -> Path:
    """Publica texto auxiliar (p. ej. marcador de cierre limpio) atómicamente."""
    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent,
            prefix=f".{target.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary_name = stream.name
            stream.write(str(content))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
        temporary_name = None
        _sync_directory(target.parent)
        return target
    except OSError as exc:
        raise ProjectStorageError(f"No se pudo escribir el marcador {target}: {exc}") from exc
    finally:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass


def _sync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        pass


class JsonProjectRepository(ProjectRepositoryPort):
    """Implementación local del puerto de persistencia de proyectos.

    Los archivos v1 se migran en memoria al leerlos. La migración en disco es
    explícita mediante ``migrate_file`` y crea una copia de seguridad por defecto.
    Las escrituras concurrentes dentro del mismo proceso se serializan por ruta.
    """

    def save(self, destination: Path, payload: Mapping[str, Any]) -> Path:
        target = Path(destination).expanduser().resolve(strict=False)
        with _path_lock(target):
            normalized = self._migrate_for_storage(payload)
            existing = self._read_existing_for_revision(target)
            if existing is not None:
                normalized["project_id"] = existing["project_id"]
                normalized["created_at"] = existing["created_at"]
                normalized["document_revision"] = int(existing["document_revision"]) + 1
            else:
                normalized.setdefault("document_revision", 1)
                normalized.setdefault("created_at", utc_timestamp())
            normalized["updated_at"] = utc_timestamp()
            self._validate_current(normalized)
            return atomic_write_json(target, normalized)

    def load(self, source: Path) -> Mapping[str, Any]:
        target = Path(source).expanduser()
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
            identity_seed, migration_timestamp = self._migration_context(target)
            normalized = migrate_project_payload(
                payload, identity_seed=identity_seed, migration_timestamp=migration_timestamp,
            )
            self._validate_current(normalized)
            return normalized
        except ProjectStorageError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ProjectMigrationError) as exc:
            raise ProjectStorageError(f"No se pudo leer el proyecto {target}: {exc}") from exc

    def migrate_file(self, source: str | Path, *, create_backup: bool = True) -> ProjectMigrationResult:
        """Migra un documento en disco; no altera el original sin backup previo."""
        target = Path(source).expanduser().resolve(strict=False)
        with _path_lock(target):
            try:
                raw_payload = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise ProjectStorageError(f"No se pudo leer el proyecto {target}: {exc}") from exc
            if not isinstance(raw_payload, dict):
                raise ProjectStorageError("El proyecto debe ser un objeto JSON.")
            previous_version = raw_payload.get("schema_version")
            if type(previous_version) is not int:
                raise ProjectStorageError("La versión del esquema del proyecto no es válida.")
            identity_seed, migration_timestamp = self._migration_context(target)
            try:
                migrated = migrate_project_payload(
                    raw_payload, identity_seed=identity_seed, migration_timestamp=migration_timestamp,
                )
            except ProjectMigrationError as exc:
                raise ProjectStorageError(str(exc)) from exc
            self._validate_current(migrated)
            if previous_version == PROJECT_SCHEMA_VERSION:
                return ProjectMigrationResult(target, previous_version, PROJECT_SCHEMA_VERSION, False)

            backup_path: Path | None = None
            if create_backup:
                backup_path = target.with_name(f"{target.name}.v{previous_version}.bak")
                if not backup_path.exists():
                    atomic_write_json(backup_path, raw_payload)
            atomic_write_json(target, migrated)
            return ProjectMigrationResult(
                target, previous_version, PROJECT_SCHEMA_VERSION, True, backup_path,
            )

    @staticmethod
    def validate_payload(payload: Any) -> None:
        try:
            normalized = migrate_project_payload(payload)
            JsonProjectRepository._validate_current(normalized)
        except ProjectMigrationError as exc:
            raise ProjectStorageError(str(exc)) from exc

    @staticmethod
    def _migrate_for_storage(
        payload: Mapping[str, Any], *, identity_seed: str | None = None,
        migration_timestamp: str | None = None,
    ) -> dict[str, Any]:
        try:
            normalized = migrate_project_payload(
                payload, identity_seed=identity_seed, migration_timestamp=migration_timestamp,
            )
        except ProjectMigrationError as exc:
            raise ProjectStorageError(str(exc)) from exc
        return normalized

    @staticmethod
    def _migration_context(target: Path) -> tuple[str, str]:
        """Deriva identidad/fecha estables para leer repetidamente un archivo v1 intacto."""
        stat = target.stat()
        timestamp = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(
            timespec="microseconds"
        ).replace("+00:00", "Z")
        identity = (
            f"{target.resolve(strict=False)}|{stat.st_dev}|{stat.st_ino}|"
            f"{stat.st_size}|{stat.st_mtime_ns}"
        )
        return identity, timestamp

    def _read_existing_for_revision(self, target: Path) -> dict[str, Any] | None:
        if not target.is_file():
            return None
        try:
            raw_payload = json.loads(target.read_text(encoding="utf-8"))
            identity_seed, migration_timestamp = self._migration_context(target)
            return self._migrate_for_storage(
                raw_payload, identity_seed=identity_seed, migration_timestamp=migration_timestamp,
            )
        except (OSError, UnicodeError, json.JSONDecodeError, ProjectStorageError) as exc:
            raise ProjectStorageError(
                f"No se sobrescribirá el proyecto existente porque no se puede validar: {target}: {exc}"
            ) from exc

    @staticmethod
    def _validate_current(payload: Any) -> None:
        if not isinstance(payload, dict):
            raise ProjectStorageError("El proyecto debe ser un objeto JSON.")
        if payload.get("format") != PROJECT_FORMAT:
            raise ProjectStorageError("El archivo no tiene el formato de proyecto Riluma.")
        if type(payload.get("schema_version")) is not int or payload.get("schema_version") != PROJECT_SCHEMA_VERSION:
            raise ProjectStorageError("La versión del esquema del proyecto no es compatible.")
        try:
            UUID(str(payload.get("project_id", "")))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProjectStorageError("El identificador UUID del proyecto no es válido.") from exc
        if type(payload.get("document_revision")) is not int or payload["document_revision"] < 1:
            raise ProjectStorageError("La revisión del documento debe ser un entero positivo.")
        for field in ("created_at", "updated_at"):
            value = payload.get(field)
            try:
                timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    raise ValueError("falta zona horaria")
            except (TypeError, ValueError) as exc:
                raise ProjectStorageError(f"El campo '{field}' debe contener una fecha ISO-8601 con zona horaria.") from exc
        if "project_name" in payload and not isinstance(payload["project_name"], str):
            raise ProjectStorageError("El nombre del proyecto debe ser texto.")
        for section in ("paths", "options", "generation", "clip_trims"):
            value = payload.get(section, {})
            if not isinstance(value, dict):
                raise ProjectStorageError(f"La sección '{section}' debe ser un objeto.")
        paths = payload.get("paths", {})
        clips = paths.get("clips", [])
        if not isinstance(clips, list) or any(not isinstance(item, str) for item in clips):
            raise ProjectStorageError("La lista de videos del proyecto no es válida.")
        for key in ("audio", "closing", "music", "watermark", "subtitle_srt", "output"):
            if key in paths and not isinstance(paths[key], str):
                raise ProjectStorageError(f"La ruta '{key}' debe ser texto.")


__all__ = [
    "JsonProjectRepository", "ProjectStorageError", "ProjectMigrationResult",
    "atomic_write_json", "atomic_write_text", "PROJECT_FORMAT", "PROJECT_SCHEMA_VERSION",
]
