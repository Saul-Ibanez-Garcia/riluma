"""Transformaciones de esquema en memoria, versionadas para proyectos Riluma."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from uuid import NAMESPACE_URL, uuid4, uuid5

PROJECT_FORMAT = "riluma-project"
CURRENT_SCHEMA_VERSION = 2


class ProjectMigrationError(ValueError):
    """El documento no puede migrarse de forma segura."""


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _migrate_v1_to_v2(
    payload: dict[str, Any], identity_seed: str | None, migration_timestamp: str | None,
) -> dict[str, Any]:
    migrated = deepcopy(payload)
    now = migration_timestamp or utc_timestamp()
    generated_id = uuid5(NAMESPACE_URL, f"riluma-project:{identity_seed}") if identity_seed else uuid4()
    migrated.setdefault("project_id", str(generated_id))
    migrated.setdefault("document_revision", 1)
    migrated.setdefault("created_at", now)
    migrated.setdefault("updated_at", now)
    migrated["schema_version"] = 2
    return migrated


MIGRATIONS: dict[int, Callable[[dict[str, Any], str | None, str | None], dict[str, Any]]] = {
    1: _migrate_v1_to_v2,
}


def migrate_project_payload(
    payload: Mapping[str, Any], *, identity_seed: str | None = None,
    migration_timestamp: str | None = None,
) -> dict[str, Any]:
    """Devuelve una copia migrada al esquema vigente sin modificar la fuente."""
    if not isinstance(payload, Mapping):
        raise ProjectMigrationError("El proyecto debe ser un objeto JSON.")
    migrated = deepcopy(dict(payload))
    if migrated.get("format") != PROJECT_FORMAT:
        raise ProjectMigrationError("El archivo no tiene el formato de proyecto Riluma.")

    version = migrated.get("schema_version")
    if type(version) is not int or version < 1:
        raise ProjectMigrationError("La versión del esquema del proyecto no es válida.")
    if version > CURRENT_SCHEMA_VERSION:
        raise ProjectMigrationError(
            f"El proyecto utiliza el esquema {version}, superior al compatible ({CURRENT_SCHEMA_VERSION})."
        )

    while version < CURRENT_SCHEMA_VERSION:
        migration = MIGRATIONS.get(version)
        if migration is None:
            raise ProjectMigrationError(f"No existe una migración del esquema {version}.")
        if version == 1:
            migrated = migration(migrated, identity_seed, migration_timestamp)
        else:
            migrated = migration(migrated)
        next_version = migrated.get("schema_version")
        if type(next_version) is not int or next_version <= version:
            raise ProjectMigrationError(f"La migración desde el esquema {version} no avanzó de versión.")
        version = next_version

    return migrated


__all__ = [
    "CURRENT_SCHEMA_VERSION", "MIGRATIONS", "PROJECT_FORMAT",
    "ProjectMigrationError", "migrate_project_payload", "utc_timestamp",
]
